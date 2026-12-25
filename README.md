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

## API para la app en Next.js
`api.py` ofrece el mismo cálculo como servicio (FastAPI). Usa `calculo.py`, igual que Streamlit, así que dan el mismo resultado.

```
pip install -r requirements-api.txt
uvicorn api:app --reload
```
La documentación interactiva queda en http://localhost:8000/docs

| Endpoint | Recibe | Devuelve |
|---|---|---|
| `POST /medicion` | Formulario con uno o varios `dxf` y, si se quiere, `pdf`, `fondo_min`, `fondo_max` y `divisor` | Totales, piezas con su dibujo y sus tramos, datos del PDF y avisos |
| `POST /calculo` | JSON con los `tramos` (largo y fondo en metros) ya corregidos | Los metros de cada tramo y el total |
| `GET /salud` | Nada | `{"estado": "ok"}` |

En `/calculo`, `aplicar_regla` puede ser `true`, `false` o no ir. Si no va, se decide por el fondo. Al corregir el fondo de un tramo, quítalo para que la regla se vuelva a decidir.

Si no se encuentra ninguna pieza, `/medicion` responde 422 con el motivo en `detail`.

### Pintar las piezas
Largo y fondo van en metros. El dibujo va en milímetros y con la Y hacia abajo, listo para SVG. Cada figura trae `path` (para `<path d>`) y `puntos` (las coordenadas).

```tsx
<svg viewBox={pieza.view_box}>
  {pieza.tramos.map((t) => (
    <g key={t.id} onClick={() => elegir(t.id)}>
      <path d={t.forma.path} fill={t.aplicar_regla ? '#F28E2B' : '#4C78A8'} fillOpacity={0.5} />
      <text x={t.etiqueta.x} y={t.etiqueta.y} fontSize={60} textAnchor="middle">{t.largo} × {t.fondo}</text>
    </g>
  ))}
  {pieza.huecos.map((h, i) => <path key={i} d={h.path} fill="white" stroke="gray" strokeDasharray="20 12" strokeWidth={4} />)}
  <path d={pieza.contorno.path} fill="none" stroke="black" strokeWidth={6} />
</svg>
```

### Pruebas
```
pip install pytest httpx
pytest
```
Las pruebas con planos reales leen la carpeta `planos/`, que no se sube al repositorio porque lleva datos de clientes. Si no está, se saltan.
