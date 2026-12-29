"""Lectura de DXF/PDF de medición y cálculo de metros lineales a facturar.

Regla de la marmolería:
  - Cada pieza se cobra entera, con su largo mayor y su fondo mayor aunque tenga
    entrantes o cambie de fondo: el material que se recorta se tira.
  - Si ese fondo está entre 0,55 y 0,65 m, se factura su largo.
  - Si no, se factura largo x fondo / 0,60.
  - Largo y fondo se redondean al centímetro más cercano antes de calcular (la mitad,
    hacia arriba). Cada pieza se redondea a dos decimales y el total suma las piezas ya
    redondeadas, como lo hace la marmolería en el papel.
"""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

import ezdxf
from shapely import affinity
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

# Capas que son cotas o adornos, no contorno de piedra
# (en inglés y en español, según el idioma del programa de medición)
CAPAS_IGNORADAS = ("acot", "dimension", "connector", "conector", "text", "etiqueta", "drawing", "dibujo")
AREA_MINIMA_PIEZA = 20_000  # mm² (0,02 m²). Lo más pequeño son marcas de canto.
TOL_PARALELO = 3  # grados: una pared algo torcida cuenta como recta; un lado inclinado, no
TOL_CIERRE = 3  # mm: una línea que se queda a esto de otra se considera que la toca


def dos_decimales(n: float | Decimal) -> float:
    """Al más cercano, y la mitad hacia arriba. `round` no vale: 0,495 lo deja en 0,49."""
    return float(Decimal(str(n)).quantize(Decimal("0.01"), ROUND_HALF_UP))


def al_centimetro(metros: float) -> float:
    """Primero al milímetro, que es lo que pone el plano, y de ahí al centímetro."""
    return dos_decimales(round(metros, 3))


@dataclass
class Reglas:
    fondo_min: float = 0.55
    fondo_max: float = 0.65
    divisor: float = 0.60

    def aplica(self, fondo_m: float) -> bool:
        return not (self.fondo_min <= al_centimetro(fondo_m) <= self.fondo_max)

    def metros(self, largo_m: float, fondo_m: float, aplicar: bool | None = None) -> tuple[float, str]:
        """Metros a facturar, ya a dos decimales. Redondea las medidas al centímetro."""
        largo_m, fondo_m = al_centimetro(largo_m), al_centimetro(fondo_m)
        if aplicar is None:
            aplicar = self.aplica(fondo_m)
        if not aplicar:
            if not self.aplica(fondo_m):
                return largo_m, "largo (fondo dentro del baremo)"
            return largo_m, "largo (regla quitada a mano)"
        exacto = Decimal(str(largo_m)) * Decimal(str(fondo_m)) / Decimal(str(self.divisor))
        return dos_decimales(exacto), f"largo × fondo ÷ {self.divisor:.2f}"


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
        Pieza(f"Pieza {n}", exteriores[i], [medir_entera(exteriores[i])], huecos[i])
        for n, i in enumerate(orden, 1)
    ]


def _angulo_frente(poly: Polygon) -> float:
    """Ángulo del frente: el lado más largo de los que van a escuadra con la pieza.

    Se busca la dirección con más metros de lados paralelos o perpendiculares a ella. Así
    un lado inclinado no hace de frente aunque sea el más largo.
    """
    coords = list(poly.exterior.coords)
    lados = [(math.hypot(x2 - x1, y2 - y1), math.degrees(math.atan2(y2 - y1, x2 - x1)))
             for (x1, y1), (x2, y2) in zip(coords, coords[1:])]

    def a_escuadra(ang: float) -> float:
        # diferencia con ang, de -45 a 45 grados, sin distinguir paralelo de perpendicular
        return round(sum(L for L, a in lados if abs((a - ang + 45) % 90 - 45) <= TOL_PARALELO))

    _, ang = max(lados, key=lambda lado: (a_escuadra(lado[1]), lado[0]))
    while ang > 90:
        ang -= 180
    while ang <= -90:
        ang += 180
    return ang


def medir_entera(poly: Polygon) -> Tramo:
    """Largo mayor por fondo mayor de la pieza, medidos según su frente."""
    minx, miny, maxx, maxy = affinity.rotate(poly, -_angulo_frente(poly), origin=poly.centroid).bounds
    return Tramo(maxx - minx, maxy - miny, poly)


def parece_ele(p: Pieza) -> bool:
    """Queda vacío más del 30 % del rectángulo que se cobra: suele ser una L a la que le falta la línea de corte."""
    if p.poligono.area > 0.98 * p.poligono.convex_hull.area:  # sin entrante: un lado inclinado, no una L
        return False
    return p.poligono.area < 0.7 * sum(t.largo_mm * t.fondo_mm for t in p.tramos)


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
