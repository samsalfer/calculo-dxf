"""Lectura de DXF/PDF de medición y cálculo de metros lineales a facturar.

Regla de la marmolería:
  - Si el fondo de un tramo está entre 0,55 y 0,65 m, se factura su largo.
  - Si no, se factura largo x fondo / 0,60.
"""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field

import ezdxf
from shapely import affinity
from shapely.geometry import LineString, Polygon, box
from shapely.ops import polygonize, unary_union

# Capas que son cotas o adornos, no contorno de piedra
# (en inglés y en español, según el idioma del programa de medición)
CAPAS_IGNORADAS = ("acot", "dimension", "connector", "conector", "text", "etiqueta", "drawing", "dibujo")
AREA_MINIMA_PIEZA = 20_000  # mm² (0,02 m²). Lo más pequeño son marcas de canto.
TOL_CORTE = 25  # mm: vértices a menos de esto se tratan como el mismo corte
TOL_FONDO = 20  # mm: tramos vecinos con fondos tan parecidos se unen
TRAMO_MINIMO = 700  # mm: muescas, chaflanes y esquinas más cortos se unen al tramo vecino
TOL_CIERRE = 3  # mm: una línea que se queda a esto de otra se considera que la toca


@dataclass
class Reglas:
    fondo_min: float = 0.55
    fondo_max: float = 0.65
    divisor: float = 0.60

    def aplica(self, fondo_m: float) -> bool:
        return not (self.fondo_min <= round(fondo_m, 3) <= self.fondo_max)

    def metros(self, largo_m: float, fondo_m: float, aplicar: bool | None = None) -> tuple[float, str]:
        if aplicar is None:
            aplicar = self.aplica(fondo_m)
        if not aplicar:
            if not self.aplica(fondo_m):
                return largo_m, "largo (fondo dentro del baremo)"
            return largo_m, "largo (regla quitada a mano)"
        return largo_m * fondo_m / self.divisor, f"largo × fondo ÷ {self.divisor:.2f}"


@dataclass
class Tramo:
    largo_mm: float
    fondo_mm: float
    poligono: Polygon | None = None  # en coordenadas del dibujo


@dataclass
class Pieza:
    nombre: str
    poligono: Polygon
    tramos: list[Tramo]
    recortes: list[Polygon] = field(default_factory=list)


# ---------------------------------------------------------------- DXF

def _capa_ignorada(capa: str) -> bool:
    capa = capa.lower()
    return any(k in capa for k in CAPAS_IGNORADAS)


def _segmentos(doc) -> list[LineString]:
    from ezdxf import path as ezpath

    segs = []
    for e in doc.modelspace():
        if _capa_ignorada(e.dxf.layer) or e.dxftype() in ("MTEXT", "TEXT", "POINT", "DIMENSION", "INSERT", "HATCH"):
            continue
        try:
            pts = [(v.x, v.y) for v in ezpath.make_path(e).flattening(1)]
        except Exception:
            continue
        pts = [(round(x, 1), round(y, 1)) for x, y in pts]
        for p, q in zip(pts, pts[1:]):
            if p != q:
                segs.append(LineString([p, q]))
    return _cerrar_huecos(segs)


def _cerrar_huecos(segs: list[LineString]) -> list[LineString]:
    """Alarga hasta el borde las líneas (cortes, cantos) que se quedan a 1-3 mm de tocarlo."""
    from shapely.geometry import Point

    extremos: dict[tuple, int] = {}
    for sg in segs:
        for c in (sg.coords[0], sg.coords[-1]):
            extremos[c] = extremos.get(c, 0) + 1
    salida = []
    for i, sg in enumerate(segs):
        coords = list(sg.coords)
        for k in (0, -1):
            c = coords[k]
            if extremos[c] > 1:  # ya está unido a otra línea
                continue
            pt = Point(c)
            mejor = None
            for j, otro in enumerate(segs):
                if j == i:
                    continue
                d = otro.distance(pt)
                if 0 < d <= TOL_CIERRE and (mejor is None or d < mejor[0]):
                    mejor = (d, otro)
            if mejor:
                # se alarga un poco más allá del borde para que lo cruce
                otro_ext = coords[-1] if k == 0 else coords[0]
                dx, dy = c[0] - otro_ext[0], c[1] - otro_ext[1]
                L = math.hypot(dx, dy)
                extra = mejor[0] + 1.0
                coords[k] = (c[0] + dx / L * extra, c[1] + dy / L * extra)
        salida.append(LineString(coords))
    return salida


def _abrir_dxf(datos: bytes):
    import os
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".dxf", delete=False) as f:
        f.write(datos)
        ruta = f.name
    try:
        return ezdxf.readfile(ruta)
    finally:
        os.unlink(ruta)


def leer_dxf(datos: bytes) -> list[Pieza]:
    doc = _abrir_dxf(datos)
    # Caras cerradas del dibujo, rellenas (sin agujeros)
    caras = [Polygon(p.exterior) for p in polygonize(unary_union(_segmentos(doc))) if p.area > 1]
    caras.sort(key=lambda p: -p.area)
    exteriores: list[Polygon] = []
    huecos: list[list[Polygon]] = []
    for c in caras:
        padre = next((i for i, e in enumerate(exteriores) if e.buffer(1).contains(c)), None)
        if padre is not None:
            # dentro de una pieza: hueco (fregadero, placa, grifo), salvo que esté dentro de otro hueco
            if not any(h.buffer(1).contains(c) for h in huecos[padre]):
                huecos[padre].append(c)
        elif c.area >= AREA_MINIMA_PIEZA:
            exteriores.append(c)
            huecos.append([])
    orden = sorted(range(len(exteriores)), key=lambda i: exteriores[i].bounds[0])
    return [
        Pieza(f"Pieza {n}", exteriores[i], descomponer(exteriores[i]), huecos[i])
        for n, i in enumerate(orden, 1)
    ]


def _angulo_frente(poly: Polygon) -> float:
    """Ángulo del lado más largo del contorno (se toma como frente)."""
    coords = list(poly.exterior.coords)
    mejor, ang = 0.0, 0.0
    for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
        L = math.hypot(x2 - x1, y2 - y1)
        if L > mejor:
            mejor, ang = L, math.degrees(math.atan2(y2 - y1, x2 - x1))
    # que los tramos salgan de izquierda a derecha
    while ang > 90:
        ang -= 180
    while ang <= -90:
        ang += 180
    return ang


def _agrupar(valores: list[float], tol: float) -> list[float]:
    valores = sorted(valores)
    grupos = [[valores[0]]]
    for v in valores[1:]:
        if v - grupos[-1][-1] <= tol:
            grupos[-1].append(v)
        else:
            grupos.append([v])
    return [sum(g) / len(g) for g in grupos]


def descomponer(poly: Polygon) -> list[Tramo]:
    """Corta la pieza en tramos a lo largo del frente donde cambia el fondo de verdad."""
    ang = _angulo_frente(poly)
    centro = poly.centroid
    rot = affinity.rotate(poly, -ang, origin=centro)
    minx, miny, maxx, maxy = rot.bounds
    xs = _agrupar([x for x, _ in rot.exterior.coords], TOL_CORTE)
    xs[0], xs[-1] = minx, maxx
    tiras = []
    for x0, x1 in zip(xs, xs[1:]):
        if x1 - x0 < 1:
            continue
        trozo = rot.intersection(box(x0, miny - 1, x1, maxy + 1))
        if trozo.area > 0:
            tiras.append([x0, x1, trozo.area])
    # unir tiras vecinas con fondo parecido
    unidas: list[list[float]] = []
    for x0, x1, a in tiras:
        if unidas:
            px0, px1, pa = unidas[-1]
            if abs(pa / (px1 - px0) - a / (x1 - x0)) <= TOL_FONDO:
                unidas[-1] = [px0, x1, pa + a]
                continue
        unidas.append([x0, x1, a])
    # [x0, x1, fondo]
    trozos = [[x0, x1, a / (x1 - x0)] for x0, x1, a in unidas]
    # Muescas, chaflanes y esquinas: un tramo corto se une al vecino de más fondo
    # y se cobra con ese fondo (el mayor, no la media).
    while len(trozos) > 1:
        cortos = [i for i, t in enumerate(trozos) if t[1] - t[0] < TRAMO_MINIMO]
        if not cortos:
            break
        i = min(cortos, key=lambda k: trozos[k][1] - trozos[k][0])
        vecinos = [j for j in (i - 1, i + 1) if 0 <= j < len(trozos)]
        j = max(vecinos, key=lambda k: trozos[k][2])
        lo, hi = sorted((i, j))
        fondo = max(trozos[lo][2], trozos[hi][2])
        trozos[lo:hi + 1] = [[trozos[lo][0], trozos[hi][1], fondo]]
    tramos = []
    for x0, x1, fondo in trozos:
        trozo = rot.intersection(box(x0, miny - 1, x1, maxy + 1))
        trozo = affinity.rotate(trozo, ang, origin=centro)
        tramos.append(Tramo(x1 - x0, fondo, trozo))
    return tramos


def huella(p: Pieza) -> tuple:
    """Identifica una pieza por su forma, aunque esté en otra posición del dibujo."""
    r = p.poligono.minimum_rotated_rectangle
    c = list(r.exterior.coords)
    lados = sorted(math.dist(c[i], c[i + 1]) for i in range(2))
    return (round(p.poligono.area / 10_000), round(lados[0] / 20), round(lados[1] / 20))


def juntar_archivos(por_archivo: dict[str, list[Pieza]]) -> tuple[list[tuple[str, Pieza]], list[str]]:
    """Junta las piezas de varios DXF sin contar dos veces la misma.

    El medidor exporta un DXF con todas las piezas y otro por pieza. Si una forma
    sale en varios archivos, se cuenta tantas veces como aparezca en el archivo
    que más veces la tenga.
    """
    usadas: dict[tuple, int] = {}
    finales: list[tuple[str, Pieza]] = []
    avisos: list[str] = []
    # primero los archivos con más piezas (el combinado)
    for nombre in sorted(por_archivo, key=lambda n: -len(por_archivo[n])):
        vistas_aqui: dict[tuple, int] = {}
        for p in por_archivo[nombre]:
            h = huella(p)
            vistas_aqui[h] = vistas_aqui.get(h, 0) + 1
            if vistas_aqui[h] > usadas.get(h, 0):
                usadas[h] = vistas_aqui[h]
                finales.append((nombre, p))
            else:
                avisos.append(f"{nombre}: {p.nombre} ({p.poligono.area / 1e6:.2f} m²) ya estaba en otro archivo, no se cuenta dos veces.")
    return finales, avisos


# ---------------------------------------------------------------- PDF

CLAVES_TRABAJO = ["Proyecto", "Medición", "Fecha", "Tienda", "Cliente", "Direccion", "Poblacion", "Movil", "Medidor"]
CLAVES_MATERIAL = ["COLOR", "CANTO", "PLINTOS", "ZOCALOS", "NOTAS"]


def leer_pdf(datos: bytes) -> dict[str, str]:
    import pdfplumber

    info: dict[str, str] = {}
    with pdfplumber.open(io.BytesIO(datos)) as pdf:
        textos = [p.extract_text() or "" for p in pdf.pages]
    todo = "\n".join(textos)
    # Datos del trabajo: la última hoja ("Informacion Extra") los trae limpios, uno por línea
    for linea in textos[-1].splitlines():
        for k in CLAVES_TRABAJO:
            if linea.startswith(k + " ") and not linea.startswith("Fecha de Montaje"):
                info.setdefault(k, linea[len(k) + 1:].strip())
    # Material, canto, zócalos y notas: bloque "Measurement" de la primera hoja
    bloque = todo.split("Measurement", 1)[-1].split("Detailed View", 1)[0]
    notas = []
    en_notas = False
    for linea in bloque.splitlines():
        for k in CLAVES_MATERIAL:
            m = re.search(rf"\b{k}\s+(.+)$", linea)
            if m:
                info.setdefault(k.capitalize(), m.group(1).strip())
                if k == "NOTAS":
                    en_notas = True
                    notas.append(m.group(1).strip())
                break
        else:
            if en_notas and not any(linea.startswith(c + " ") for c in CLAVES_TRABAJO):
                notas.append(linea.strip())
    if notas:
        info["Notas"] = " · ".join(n for n in notas if n)
    return info
