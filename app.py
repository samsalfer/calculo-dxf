import io

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

from calculo import Reglas, al_centimetro, juntar_archivos, leer_dxf, leer_pdf, parece_ele

st.set_page_config(page_title="Metros lineales", page_icon="📐", layout="wide")
st.title("📐 Calculadora de metros lineales")
st.caption("Sube los DXF de la medición y, si quieres, el PDF para los datos del trabajo.")

with st.sidebar:
    st.header("Regla de facturación")
    fmin = st.number_input("Fondo mínimo del baremo (m)", value=0.55, step=0.01, format="%.2f")
    fmax = st.number_input("Fondo máximo del baremo (m)", value=0.65, step=0.01, format="%.2f")
    div = st.number_input("Fondo de referencia (m)", value=0.60, step=0.01, format="%.2f")
    st.markdown(
        f"Si el fondo está entre **{fmin:.2f}** y **{fmax:.2f} m**, se factura el largo. "
        f"Si no, **largo × fondo ÷ {div:.2f}**. Cada pieza se cobra entera, con su largo "
        "y su fondo mayores, porque lo que se recorta se tira. Las medidas se redondean al centímetro y se suman "
        "las piezas ya redondeadas. En la tabla puedes quitar o poner la regla en cada tramo."
    )
    st.divider()
    precio = st.number_input("Precio por metro lineal (€, opcional)", value=0.0, step=10.0)
reglas = Reglas(fmin, fmax, div)

c1, c2 = st.columns([2, 1])
# Sin filtro de tipo: en Android el selector oculta los .dxf si se filtra
dxfs = c1.file_uploader("DXF de la medición", accept_multiple_files=True)
pdf = c2.file_uploader("PDF de la medición (opcional)")
if pdf and not pdf.name.lower().endswith(".pdf"):
    st.warning(f"{pdf.name} no es un PDF, lo ignoro.")
    pdf = None
if dxfs:
    otros = [f.name for f in dxfs if not f.name.lower().endswith(".dxf")]
    if otros:
        st.warning("No son DXF y los ignoro: " + ", ".join(otros))
    dxfs = [f for f in dxfs if f.name.lower().endswith(".dxf")]

if pdf:
    try:
        info = leer_pdf(pdf.getvalue())
        if info:
            with st.expander("Datos del trabajo", expanded=True):
                cols = st.columns(3)
                for i, (k, v) in enumerate(info.items()):
                    cols[i % 3].markdown(f"**{k}:** {v}")
                if info.get("Zocalos", "").upper().startswith("S"):
                    st.warning("El plano dice que lleva zócalo. Añádelo abajo en la tabla como un tramo más.")
    except Exception as e:  # PDF de otro programa
        st.error(f"No he podido leer el PDF: {e}")

if not dxfs:
    st.info("Sube al menos un DXF para empezar.")
    st.stop()

por_archivo = {}
for f in dxfs:
    try:
        por_archivo[f.name] = leer_dxf(f.getvalue())
    except Exception as e:
        st.error(f"{f.name}: no se ha podido leer ({e}).")
piezas, avisos = juntar_archivos(por_archivo)
for a in avisos:
    st.info(a)
for _, p in piezas:
    if parece_ele(p):
        st.warning(f"{p.nombre}: parece una L sin línea de corte y se cuenta el rectángulo entero. Revísala.")
if not piezas:
    st.error("No he encontrado ninguna pieza cerrada en los DXF.")
    st.stop()

# ---------- dibujo
COLORES = ["#4C78A8", "#59A14F", "#F28E2B", "#B07AA1", "#76B7B2", "#EDC948", "#E15759"]
filas = []
n_tramo = 0
cols = st.columns(min(len(piezas), 2))
for k, (archivo, p) in enumerate(piezas):
    fig, ax = plt.subplots(figsize=(7, 3.2))
    for t in p.tramos:
        color = COLORES[n_tramo % len(COLORES)]
        n_tramo += 1
        geoms = getattr(t.poligono, "geoms", [t.poligono])
        for g in geoms:
            x, y = g.exterior.xy
            ax.fill(x, y, color=color, alpha=0.55, lw=0)
        zona = t.poligono
        for h in p.recortes:
            zona = zona.difference(h.buffer(40))
        c = (zona if not zona.is_empty else t.poligono).representative_point()
        ax.text(c.x, c.y, f"T{n_tramo}\n{t.largo_mm:.0f} × {t.fondo_mm:.0f}", ha="center", va="center", fontsize=8)
        filas.append({
            "Pieza": f"{p.nombre} ({archivo})",
            "Tramo": f"T{n_tramo}",
            "Largo (m)": al_centimetro(t.largo_mm / 1000),
            "Fondo (m)": al_centimetro(t.fondo_mm / 1000),
            "Aplicar regla": reglas.aplica(t.fondo_mm / 1000),
        })
    x, y = p.poligono.exterior.xy
    ax.plot(x, y, color="black", lw=1.2)
    for h in p.recortes:
        x, y = h.exterior.xy
        ax.fill(x, y, color="white")
        ax.plot(x, y, color="grey", lw=0.8, ls="--")
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(f"{p.nombre} · {p.poligono.area / 1e6:.2f} m² · {len(p.recortes)} huecos", fontsize=10)
    cols[k % len(cols)].pyplot(fig, width="stretch")
    plt.close(fig)

# ---------- tabla editable
st.subheader("Tramos")
st.caption("Puedes corregir largo y fondo, activar o quitar la regla en un tramo, o añadir filas (por ejemplo el zócalo). Medidas en metros.")
df = st.data_editor(pd.DataFrame(filas), num_rows="dynamic", width="stretch", key="tabla",
                    column_config={"Largo (m)": st.column_config.NumberColumn(format="%.3f"),
                                   "Fondo (m)": st.column_config.NumberColumn(format="%.3f"),
                                   "Aplicar regla": st.column_config.CheckboxColumn(default=False)})
df = df.dropna(subset=["Largo (m)", "Fondo (m)"]).copy()
df["Aplicar regla"] = df["Aplicar regla"].fillna(False).astype(bool)
calc = [reglas.metros(l, f, a) for l, f, a in zip(df["Largo (m)"], df["Fondo (m)"], df["Aplicar regla"])]
df["Cálculo"] = [c[1] for c in calc]
df["Metros a facturar"] = [c[0] for c in calc]
st.dataframe(df, width="stretch", hide_index=True)

total = round(sum(c[0] for c in calc), 2)
m1, m2, m3 = st.columns(3)
m1.metric("Metros lineales a facturar", f"{total:.2f} m")
m2.metric("Largo real", f"{df['Largo (m)'].sum():.2f} m")
if precio:
    m3.metric("Importe material", f"{total * precio:,.2f} €".replace(",", "X").replace(".", ",").replace("X", "."))

buf = io.StringIO()
df.to_csv(buf, index=False, sep=";", decimal=",")
st.download_button("Descargar CSV", buf.getvalue().encode("utf-8-sig"), "metros-lineales.csv", "text/csv")
