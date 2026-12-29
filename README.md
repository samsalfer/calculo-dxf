# Calculadora de metros lineales (MVP)

Sube los DXF de la medición (y opcionalmente el PDF) y calcula los metros lineales a facturar.

**Regla:** cada pieza se cobra entera, con su largo mayor y su fondo mayor. El material que se recorta se tira, así que los entrantes, las muescas y los cambios de fondo no descuentan nada ni parten la pieza.
- Fondo entre 0,55 y 0,65 m → se factura el largo.
- Si no → largo × fondo ÷ 0,60.
- Cada pieza da un solo tramo. Los huecos de fregadero, placa y grifo no se descuentan.
- Una L suele ir en varias piezas, separadas por una línea de corte. Si llega sin ella, se cuenta el rectángulo entero y sale un aviso para revisarla.
- Las líneas de canto o corte separan piezas aunque les falten 1-3 mm para tocar el borde (por ejemplo, un faldón dibujado pegado a la encimera).

Los tres valores se pueden cambiar en la barra lateral.

## Archivos
- `app.py`: la interfaz de Streamlit.
- `calculo.py`: lectura del DXF, medidas de cada pieza, regla y lectura del PDF.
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
