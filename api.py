"""API de medición: recibe los DXF y devuelve los metros a facturar y el dibujo.

Usa el mismo motor que la app de Streamlit (calculo.py), así que dan lo mismo.
Arrancar en local:  uvicorn api:app --reload   (documentación en /docs)

Clave: si existe la variable API_CLAVE, hay que mandarla en la cabecera X-API-Key.
Publicada (Dockerfile) es obligatoria: sin ella la API no arranca.
"""
from __future__ import annotations

import hmac
import os
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from calculo import Pieza, Reglas, al_centimetro, juntar_archivos, leer_dxf, leer_pdf, parece_ele

CLAVE = os.environ.get("API_CLAVE", "").strip()
PUBLICADA = os.environ.get("API_PUBLICADA") == "1"
if PUBLICADA and len(CLAVE) < 32:
    raise RuntimeError("Falta API_CLAVE, o tiene menos de 32 caracteres. Publicada no puede ir sin clave.")

app = FastAPI(
    title="Medición de encimeras",
    description="Metros lineales a facturar y dibujo de las piezas a partir de los DXF de la medición.",
    version="1.3.0",
    # publicada no enseña la documentación
    **(dict(docs_url=None, redoc_url=None, openapi_url=None) if PUBLICADA else {}),
)


@app.middleware("http")
async def pedir_clave(request: Request, seguir):
    """Va antes de leer el cuerpo: sin clave no se procesa ningún archivo."""
    if CLAVE and request.url.path != "/salud":
        if not hmac.compare_digest(request.headers.get("x-api-key", "").encode(), CLAVE.encode()):
            return JSONResponse({"detail": "Clave no válida."}, status_code=401)
    return await seguir(request)


# ---------------------------------------------------------------- modelos

class ReglasDatos(BaseModel):
    """Baremo, en metros."""
    fondo_min: float = Field(0.55, gt=0, allow_inf_nan=False)
    fondo_max: float = Field(0.65, gt=0, allow_inf_nan=False)
    divisor: float = Field(0.60, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _orden(self):
        if self.fondo_min > self.fondo_max:
            raise ValueError("fondo_min no puede ser mayor que fondo_max")
        return self


class Punto(BaseModel):
    x: float
    y: float


class Forma(BaseModel):
    """Una figura del dibujo, en mm y con la Y hacia abajo, como en SVG."""
    puntos: list[list[tuple[float, float]]] = Field(description="Un polígono cerrado por cada parte de la figura.")
    path: str = Field(description="Lo mismo, listo para el atributo d de <path>.")


class TramoCalculado(BaseModel):
    id: str
    pieza: str
    largo: float = Field(description="Metros, al centímetro")
    fondo: float = Field(description="Metros, al centímetro")
    aplicar_regla: bool = Field(description="true: largo × fondo ÷ divisor. false: se factura el largo.")
    regla: str
    metros: float = Field(description="Metros lineales a facturar, a dos decimales")


class TramoDibujado(TramoCalculado):
    forma: Forma
    etiqueta: Punto = Field(description="Dónde escribir el texto sin pisar los huecos")


class PiezaMedida(BaseModel):
    id: str
    nombre: str
    archivo: str
    area_m2: float
    ancho: float = Field(description="Ancho del dibujo, mm")
    alto: float = Field(description="Alto del dibujo, mm")
    view_box: str
    contorno: Forma
    huecos: list[Forma]
    tramos: list[TramoDibujado]


class Totales(BaseModel):
    metros: float = Field(description="Metros lineales a facturar")
    largo_real: float


class Medicion(BaseModel):
    totales: Totales
    piezas: list[PiezaMedida]
    trabajo: dict[str, str] = Field(description="Datos del PDF. Vacío si no se manda o no se puede leer.")
    avisos: list[str]
    reglas: ReglasDatos


class TramoEntrada(BaseModel):
    id: str = ""
    pieza: str = ""
    largo: float = Field(gt=0, le=20, allow_inf_nan=False, description="Metros")
    fondo: float = Field(gt=0, le=4, allow_inf_nan=False, description="Metros")
    aplicar_regla: bool | None = Field(None, description="Sin valor, se decide por el fondo.")


class CalculoEntrada(BaseModel):
    tramos: list[TramoEntrada] = Field(min_length=1, max_length=200)
    reglas: ReglasDatos = Field(default_factory=ReglasDatos)


class CalculoSalida(BaseModel):
    totales: Totales
    tramos: list[TramoCalculado]


# ---------------------------------------------------------------- cálculo

def _calcular(tramos: list[TramoEntrada], datos: ReglasDatos) -> CalculoSalida:
    reglas = Reglas(datos.fondo_min, datos.fondo_max, datos.divisor)
    salida, total, largo_real = [], 0.0, 0.0
    for t in tramos:
        largo, fondo = al_centimetro(t.largo), al_centimetro(t.fondo)
        aplicar = reglas.aplica(fondo) if t.aplicar_regla is None else t.aplicar_regla
        metros, regla = reglas.metros(largo, fondo, aplicar)
        total += metros
        largo_real += largo
        salida.append(TramoCalculado(id=t.id, pieza=t.pieza, largo=largo, fondo=fondo,
                                     aplicar_regla=aplicar, regla=regla, metros=metros))
    # el total suma los tramos ya redondeados, igual que en Streamlit y en el presupuesto
    return CalculoSalida(totales=Totales(metros=round(total, 2), largo_real=round(largo_real, 2)), tramos=salida)


# ---------------------------------------------------------------- dibujo

def _forma(geom: BaseGeometry, x0: float, y1: float) -> Forma:
    """Pasa a coordenadas de pantalla: origen arriba a la izquierda de la pieza."""
    partes = [g for g in getattr(geom, "geoms", [geom]) if isinstance(g, Polygon) and not g.is_empty]
    puntos = [[(round(x - x0, 1), round(y1 - y, 1)) for x, y in g.exterior.coords[:-1]] for g in partes]
    path = " ".join("M" + " L".join(f"{x:g} {y:g}" for x, y in anillo) + " Z" for anillo in puntos)
    return Forma(puntos=puntos, path=path)


def _dibujar(n: int, archivo: str, p: Pieza, tramos: list[TramoCalculado]) -> PiezaMedida:
    x0, y0, x1, y1 = p.poligono.bounds
    ancho, alto = round(x1 - x0, 1), round(y1 - y0, 1)
    dibujados = []
    for t, calculado in zip(p.tramos, tramos):
        libre = t.poligono
        for h in p.recortes:
            libre = libre.difference(h.buffer(40))
        c = (t.poligono if libre.is_empty else libre).representative_point()
        dibujados.append(TramoDibujado(
            **calculado.model_dump(),
            forma=_forma(t.poligono, x0, y1),
            etiqueta=Punto(x=round(c.x - x0, 1), y=round(y1 - c.y, 1)),
        ))
    return PiezaMedida(
        id=f"p{n}", nombre=f"Pieza {n}", archivo=archivo, area_m2=round(p.poligono.area / 1e6, 3),
        ancho=ancho, alto=alto, view_box=f"0 0 {ancho:g} {alto:g}",
        contorno=_forma(p.poligono, x0, y1), huecos=[_forma(h, x0, y1) for h in p.recortes], tramos=dibujados,
    )


# ---------------------------------------------------------------- endpoints

@app.get("/salud")
def salud() -> dict[str, str]:
    return {"estado": "ok"}


@app.post("/medicion")
def medicion(
    dxf: Annotated[list[UploadFile], File(description="Uno o varios DXF de la misma medición")],
    pdf: Annotated[UploadFile | None, File(description="PDF de la medición, opcional")] = None,
    fondo_min: Annotated[float, Form(gt=0, allow_inf_nan=False)] = 0.55,
    fondo_max: Annotated[float, Form(gt=0, allow_inf_nan=False)] = 0.65,
    divisor: Annotated[float, Form(gt=0, allow_inf_nan=False)] = 0.60,
) -> Medicion:
    """Lee los DXF y devuelve cada pieza con su dibujo, sus tramos y los metros a facturar."""
    if fondo_min > fondo_max:
        raise HTTPException(422, "fondo_min no puede ser mayor que fondo_max")
    reglas = ReglasDatos(fondo_min=fondo_min, fondo_max=fondo_max, divisor=divisor)
    avisos: list[str] = []

    por_archivo: dict[str, list[Pieza]] = {}
    for f in dxf:
        nombre = f.filename or "sin nombre"
        if not nombre.lower().endswith(".dxf"):
            avisos.append(f"{nombre}: no es un DXF, se ignora.")
            continue
        base, n = nombre, 2
        while nombre in por_archivo:  # dos archivos distintos con el mismo nombre
            nombre, n = f"{base} ({n})", n + 1
        try:
            por_archivo[nombre] = leer_dxf(f.file.read())
        except Exception:
            avisos.append(f"{nombre}: no se ha podido leer.")
    piezas, repetidas = juntar_archivos(por_archivo)
    avisos += repetidas
    if not piezas:
        raise HTTPException(422, " ".join(["No hay ninguna pieza cerrada en los DXF.", *avisos]))

    avisos += [f"Pieza {n}: parece una L sin línea de corte y se cuenta el rectángulo entero. Revísala antes de enviar el presupuesto."
               for n, (_, p) in enumerate(piezas, 1) if parece_ele(p)]

    trabajo: dict[str, str] = {}
    if pdf is not None:
        try:
            trabajo = leer_pdf(pdf.file.read())
        except Exception:
            avisos.append(f"{pdf.filename}: no se ha podido leer el PDF.")
        if trabajo.get("Zocalos", "").upper().startswith("S"):
            avisos.append("El plano dice que lleva zócalo: hay que añadirlo como un tramo más.")

    entradas = [
        TramoEntrada.model_construct(id=f"p{n}-t{k}", pieza=f"Pieza {n}", largo=t.largo_mm / 1000,
                                     fondo=t.fondo_mm / 1000, aplicar_regla=None)
        for n, (_, p) in enumerate(piezas, 1) for k, t in enumerate(p.tramos, 1)
    ]
    calculo = _calcular(entradas, reglas)
    pendientes = iter(calculo.tramos)
    return Medicion(
        totales=calculo.totales,
        piezas=[_dibujar(n, archivo, p, [next(pendientes) for _ in p.tramos])
                for n, (archivo, p) in enumerate(piezas, 1)],
        trabajo=trabajo, avisos=avisos, reglas=reglas,
    )


@app.post("/calculo")
def calculo(datos: CalculoEntrada) -> CalculoSalida:
    """Recalcula los metros con los tramos corregidos a mano, sin volver a subir los DXF."""
    return _calcular(datos.tramos, datos.reglas)
