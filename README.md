# Calculadora de metros lineales (MVP)

Sube los DXF de la medición (y opcionalmente el PDF) y calcula los metros lineales a facturar.

**Regla:** cada pieza se corta en tramos según cambia el fondo.
- Fondo entre 0,55 y 0,65 m → se factura el largo.
- Si no → largo × fondo ÷ 0,60.
- La regla va por pieza. Una pieza solo se parte en tramos cuando el fondo cambia de verdad en más de 70 cm de largo. Las muescas, chaflanes y esquinas más cortos se unen al tramo vecino y se cuentan con su fondo mayor.
- Las líneas de canto o corte separan piezas aunque les falten 1-3 mm para tocar el borde (por ejemplo, un faldón dibujado pegado a la encimera).

Los tres valores se pueden cambiar en la barra lateral.

## Archivos
- `app.py`: la interfaz de Streamlit.
- `calculo.py`: lectura del DXF, tramos, regla y lectura del PDF.
- `requirements.txt`: dependencias.

## Probar en tu ordenador
```
pip install -r requirements.txt
streamlit run app.py
```

## Subir a Streamlit Community Cloud
1. Crea un repositorio en GitHub con estos tres archivos.
2. En share.streamlit.io: *Create app* → elige el repositorio → archivo principal `app.py` → *Deploy*.

## Notas
- Si subes varios DXF de la misma medición (el combinado, el Exploded View y los de cada pieza), las piezas repetidas se cuentan una sola vez.
- El frente se toma como el lado más largo de cada pieza.
- La tabla es editable: puedes corregir un tramo, activar o quitar la regla en cada uno, o añadir el zócalo a mano.
