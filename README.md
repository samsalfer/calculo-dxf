# Calculadora de metros lineales (MVP)

Sube los DXF de la medición (y opcionalmente el PDF) y calcula los metros lineales a facturar.

**Regla:** cada pieza se cobra entera, con su largo mayor y su fondo mayor. El material que se recorta se tira, así que los entrantes, las muescas y los cambios de fondo no descuentan nada ni parten la pieza.
- Fondo entre 0,55 y 0,65 m → se factura el largo.
- Si no → largo × fondo ÷ 0,60.
- Largo y fondo se redondean al centímetro más cercano (la mitad, hacia arriba: 0,495 pasa a 0,50). Cada pieza se redondea a dos decimales y el total suma las piezas ya redondeadas.
- Cada pieza da un solo tramo. Los huecos de fregadero, placa y grifo no se descuentan.
- Una L suele ir en varias piezas, separadas por una línea de corte. Si llega sin ella, se cuenta el rectángulo entero y la API añade un aviso para revisarla.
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
- El frente es el lado más largo de los que van a escuadra. Un lado inclinado no cuenta como frente aunque sea el más largo.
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

### Clave
Si existe la variable `API_CLAVE`, hay que mandarla en la cabecera `X-API-Key`; si no, responde 401. `/salud` no la pide. En local, sin la variable, funciona sin clave.

Publicada (`Dockerfile`), la clave es obligatoria: si falta o tiene menos de 32 caracteres, la API no arranca. Tampoco enseña la documentación. La clave solo debe tenerla el servidor de la app, nunca el navegador.

### Publicar en Google Cloud Run
Está preparada, sin publicar. Hace falta una cuenta de Google Cloud con facturación y un secreto `calculo-dxf-clave` con la clave.

```
gcloud run deploy calculo-dxf --source . --region europe-southwest1 --allow-unauthenticated --max-instances 2 --memory 1Gi --update-secrets API_CLAVE=calculo-dxf-clave:latest
```
`--allow-unauthenticated` deja llegar las peticiones; quien no traiga la clave recibe un 401. Solo se suben `api.py`, `calculo.py` y `requirements-api.txt`, nunca `planos/`.

### Pintar las piezas
Largo y fondo van en metros. El dibujo va en milímetros y con la Y hacia abajo, listo para SVG. Cada figura trae `path` (para `<path d>`) y `puntos` (las coordenadas).

```tsx
<svg viewBox={pieza.view_box}>
  {pieza.tramos.map((t) => (
    <g key={t.id} onClick={() => elegir(t.id)}>
      <path d={t.forma.path} fill={t.aplicar_regla ? '#F28E2B' : '#4C78A8'} fillOpacity={0.5} />
      <text x={t.etiqueta.x} y={t.etiqueta.y} fontSize={40} textAnchor="middle">{t.largo} × {t.fondo}</text>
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
Las pruebas del repositorio usan piezas inventadas. Los planos reales y sus pruebas están en `planos/`, solo en local: llevan datos de clientes y no se suben.
