import importlib
import io
from pathlib import Path

import ezdxf
import pytest
from fastapi.testclient import TestClient
from shapely import affinity
from shapely.geometry import Polygon

import api
from api import app

cliente = TestClient(app)
PLANOS = Path(__file__).parent / "planos"  # planos reales, solo en local


def dxf(*contornos) -> bytes:
    doc = ezdxf.new()
    for puntos in contornos:
        doc.modelspace().add_lwpolyline(puntos, close=True)
    salida = io.StringIO()
    doc.write(salida)
    return salida.getvalue().encode()


def rect(x, y, ancho, alto):
    return [(x, y), (x + ancho, y), (x + ancho, y + alto), (x, y + alto)]


def medir(*archivos, **datos):
    return cliente.post("/medicion", files=[("dxf", a) for a in archivos], data=datos)


def test_regla_dibujo_y_hueco():
    r = medir(("a.dxf", dxf(rect(100, 100, 2000, 600), rect(500, 200, 500, 400), rect(5000, 0, 1000, 900))))
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["totales"] == {"metros": 3.5, "largo_real": 3.0}  # 2,00 + 1,00 × 0,90 ÷ 0,60
    p1, p2 = m["piezas"]
    assert (p1["view_box"], len(p1["huecos"])) == ("0 0 2000 600", 1)
    # Y hacia abajo: el hueco está a 100 mm del borde inferior y también del superior
    assert sorted(map(tuple, p1["huecos"][0]["puntos"][0])) == [(400, 100), (400, 500), (900, 100), (900, 500)]
    assert p1["contorno"]["path"].startswith("M") and p1["contorno"]["path"].endswith("Z")
    assert [p1["tramos"][0]["aplicar_regla"], p2["tramos"][0]["aplicar_regla"]] == [False, True]


def test_la_y_se_invierte():
    ele = [(0, 0), (3000, 0), (3000, 600), (1000, 600), (1000, 1500), (0, 1500)]
    p = medir(("l.dxf", dxf(ele))).json()["piezas"][0]
    puntos = set(map(tuple, p["contorno"]["puntos"][0]))
    assert (3000, 1500) in puntos and (3000, 0) not in puntos  # el brazo largo queda abajo
    assert [t["id"] for t in p["tramos"]] == ["p1-t1"]


def test_aviso_de_ele_sin_corte():
    ele = [(0, 0), (3000, 0), (3000, 600), (600, 600), (600, 2000), (0, 2000)]
    assert "L sin línea de corte" in medir(("l.dxf", dxf(ele))).json()["avisos"][0]
    # con su corte son dos piezas, cada una con su cuenta, y sin aviso
    m = medir(("l.dxf", dxf(ele, rect(0, 600, 600, 1400)))).json()
    assert (m["totales"]["metros"], m["avisos"]) == (4.4, [])


def test_la_pieza_se_cobra_entera():
    """Aunque cambie de fondo: su largo mayor por su fondo mayor, y también si está girada."""
    pieza = Polygon([(0, 0), (2300, 0), (2300, 850), (1200, 850), (1200, 630), (0, 630)])
    for giro in (0, 90, 30):
        puntos = list(affinity.rotate(pieza, giro).exterior.coords[:-1])
        m = medir(("a.dxf", dxf(puntos))).json()
        (t,) = m["piezas"][0]["tramos"]
        assert (t["largo"], t["fondo"], m["totales"]["metros"]) == (2.3, 0.85, 3.26)
        assert t["forma"] == m["piezas"][0]["contorno"]  # sin línea de corte


def test_redondeo_como_en_el_papel():
    """Medidas al centímetro, piezas a dos decimales y suma de las piezas ya redondeadas."""
    casos = [((1.719, 0.495), (1.72, 0.5, 1.43)), ((3.1278, 1.1), (3.13, 1.1, 5.74)), ((1.002, 1.1), (1.0, 1.1, 1.83)),
             ((1.008, 0.1), (1.01, 0.1, 0.17)), ((1.7565, 0.616), (1.76, 0.62, 1.76)),
             ((0.9, 0.47), (0.9, 0.47, 0.71)),  # 0,705 justo: hacia arriba
             ((2, 0.545), (2.0, 0.55, 2.0)), ((2, 0.655), (2.0, 0.66, 2.2))]  # el baremo mira el fondo ya redondeado
    r = cliente.post("/calculo", json={"tramos": [{"largo": l, "fondo": f} for (l, f), _ in casos]}).json()
    assert [(t["largo"], t["fondo"], t["metros"]) for t in r["tramos"]] == [esperado for _, esperado in casos]
    assert r["totales"]["metros"] == round(sum(e[2] for _, e in casos), 2)


def test_lado_inclinado():
    """Se mide por los lados rectos aunque el inclinado sea el más largo, y no es una L."""
    pieza = Polygon([(0, 0), (1002, 0), (1002, 460), (942, 460)])
    for giro in (0, 90, 30):
        m = medir(("a.dxf", dxf(list(affinity.rotate(pieza, giro).exterior.coords[:-1])))).json()
        (t,) = m["piezas"][0]["tramos"]
        assert (t["largo"], t["fondo"], t["metros"], m["avisos"]) == (1.0, 0.46, 0.77, [])


def test_repetidas_y_mismo_nombre():
    uno, dos = dxf(rect(0, 0, 2000, 600)), dxf(rect(0, 0, 1000, 600))
    m = medir(("a.dxf", uno), ("b.dxf", uno)).json()
    assert m["totales"]["metros"] == 2 and len(m["avisos"]) == 1
    assert medir(("a.dxf", uno), ("a.dxf", dos)).json()["totales"]["metros"] == 3


def test_archivos_malos():
    bueno = ("a.dxf", dxf(rect(0, 0, 2000, 600)))
    m = medir(bueno, ("foto.jpg", b"x"), ("roto.dxf", b"x")).json()
    assert m["totales"]["metros"] == 2 and len(m["avisos"]) == 2
    assert medir(("roto.dxf", b"x")).status_code == 422
    assert medir(bueno, fondo_min="0.7").status_code == 422
    r = cliente.post("/medicion", files=[("dxf", bueno), ("pdf", ("p.pdf", b"x"))])
    assert r.status_code == 200 and r.json()["trabajo"] == {} and len(r.json()["avisos"]) == 1


def test_calculo():
    tramos = [{"id": "a", "largo": 2, "fondo": 0.6}, {"id": "b", "largo": 1, "fondo": 0.9},
              {"id": "c", "largo": 1, "fondo": 0.9, "aplicar_regla": False}]
    r = cliente.post("/calculo", json={"tramos": tramos}).json()
    assert [t["metros"] for t in r["tramos"]] == [2, 1.5, 1] and r["totales"]["metros"] == 4.5
    assert cliente.post("/calculo", json={"tramos": [{"largo": 0, "fondo": 1}]}).status_code == 422


def test_clave(monkeypatch):
    monkeypatch.setattr(api, "CLAVE", "a" * 32)
    bueno = [("dxf", ("a.dxf", dxf(rect(0, 0, 2000, 600))))]
    assert cliente.get("/salud").status_code == 200
    for cabecera in ({}, {"X-API-Key": "otra"}):
        assert cliente.post("/medicion", files=bueno, headers=cabecera).status_code == 401
        assert cliente.post("/calculo", json={}, headers=cabecera).status_code == 401
    assert cliente.post("/medicion", files=bueno, headers={"X-API-Key": "a" * 32}).status_code == 200


def test_publicada_exige_clave(monkeypatch):
    monkeypatch.setenv("API_PUBLICADA", "1")
    monkeypatch.setenv("API_CLAVE", "corta")
    try:
        with pytest.raises(RuntimeError):
            importlib.reload(api)
        monkeypatch.setenv("API_CLAVE", "a" * 32)
        importlib.reload(api)
        assert TestClient(api.app).get("/docs", headers={"X-API-Key": "a" * 32}).status_code == 404
    finally:
        monkeypatch.undo()
        importlib.reload(api)


@pytest.mark.skipif(not PLANOS.exists(), reason="sin planos reales")
@pytest.mark.parametrize("patron, metros", [
    ("CINTA SALGUERO.dxf", 7.82), ("CINTA SALGUERO_Exploded View.dxf", 7.82), ("CINTA SALGUERO*.dxf", 7.82),
    ("PALOMA.dxf", 10.67), ("MARIA JULIA.dxf", 4.69), ("MARIA JULIA_Vista Expandida.dxf", 4.69), ("MARIA JULIA*.dxf", 4.69),
    ("DOBLES.dxf", 13.72),  # la marmolería, 13,89: el DXF trae dos de las tres tiras de 0,10
])
def test_planos_reales(patron, metros):
    m = medir(*[(f.name, f.read_bytes()) for f in sorted(PLANOS.glob(patron))]).json()
    assert m["totales"]["metros"] == metros and not any("una L" in a for a in m["avisos"])
    # recalcular con lo que devuelve la medición da lo mismo
    tramos = [t for p in m["piezas"] for t in p["tramos"]]
    assert cliente.post("/calculo", json={"tramos": tramos}).json()["totales"] == m["totales"]
