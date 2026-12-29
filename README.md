# Radar de Remates

Apartamentos y locales en remate y venta directa (SAE, CISA, Davivienda, Bancolombia,
Contraloría, El Martillo y Banco Agrario) en Bogotá, Medellín,
Cali, Barranquilla, Cartagena y Bucaramanga (con sus áreas metropolitanas), ordenados por
**margen frente al mercado**.

## Uso

```bash
pip install -r requirements.txt

# 1. Referencia de mercado (Fincaraíz + portal Tu360 de Bancolombia). ~80 min; mensual basta.
python -m mercado.actualizar

# 2. Remates de todas las fuentes -> data/remates.json y data/remates.csv (~40 min)
python run_all.py

# Recalcular márgenes tras cambiar costos en config.yaml (sin volver a scrapear)
python run_all.py --solo-margenes

# Probar una fuente con pocos inmuebles (escribe en data/prueba/)
python run_all.py --fuentes sae --limite 20 --prueba
```

## Actualización automática

`.github/workflows/actualizar.yml` corre todos los días todas las fuentes, marca los inmuebles
**nuevos** (aparecieron desde la corrida anterior) y los **salidos** (`data/salidos.json`,
vendidos o retirados) y publica la app. El día 1 de cada mes también actualiza la referencia de
mercado. No escribe en el repositorio: el estado entre corridas queda en la caché de GitHub
Actions y los datos de cada corrida como artefacto descargable (90 días). Se puede lanzar a mano
en *Actions → Actualizar datos → Run workflow*.

La corrida diaria la lanza una tarea programada de Claude cada madrugada (~5:10 a. m. hora de
Colombia), porque GitHub arranca los cron con horas de retraso. El cron de las 9:17 a. m. es solo
un respaldo: no corre si ya hubo una corrida exitosa en las últimas 12 horas.

Davivienda (y a veces la Rama Judicial) bloquea a los servidores de GitHub (403). Por eso, antes
de lanzar la corrida, la misma tarea de Claude corre desde un entorno donde sí responden

```bash
python run_all.py --fuentes davivienda,bancolombia,rama --exportar data/externos
```

y publica el resultado en la rama `datos-externos`. La corrida usa esos archivos solo si la
fuente falla o llega vacía desde GitHub y el respaldo tiene ≤ 10 días.

Los inmuebles que el portal sigue mostrando pero ya se vendieron van en `excluir` de
`config.yaml`.

## App

`app/` es una página estática (Leaflet + OpenStreetMap) que lee `data/remates.json`.
Localmente: `python -m http.server` en la raíz del repo y abrir `http://localhost:8000/app/`.
Se publica en GitHub Pages con `.github/workflows/pages.yml`.

## Cómo se calcula el margen

- `margen_pct = 1 − precio_m2 ÷ precio_m2_mercado`
- `precio_m2_mercado`: mediana de anuncios del mismo tipo, en este orden: mismo barrio (≥ 5
  anuncios) → a ≤ 1 km → a ≤ 2 km → mediana de la ciudad. Si hay suficientes, solo anuncios de
  tamaño parecido (0,5× a 2× el área). El nivel usado queda en `mercado_nivel`.
- `margen_neto_pct` descuenta los costos de `config.yaml` (escritura, impuesto de remate,
  remodelación, tenencia, descuento de cierre y comisión).
- `revisar` lista motivos para desconfiar de un margen (pocos comparables, tamaño atípico,
  precio sospechosamente bajo).

## Pistas sin precio

La SAE publica cientos de inmuebles en "próxima venta" sin precio. Se guardan con
`sin_precio: true` y `valor_mercado` (mediana del m² de la zona × área) para seguirlos: en la
app salen con pin morado punteado y el filtro "Con y sin precio"; el informe diario elige las
mejores (ubicación, tamaño de flip, ocupación) en "Pistas sin precio publicado". En el portal
de la SAE se puede manifestar interés para que las programen.

Se descartan, en todas las fuentes, garajes, parqueaderos, cuartos útiles y kioscos de menos de
12 m² que el portal etiqueta como local o apartamento, y las cuotas parte de un inmueble.

## Estructura

```
scrapers/   una fuente por archivo (sae, cisa, davivienda, bancolombia, aval, rama, judiciales, bbva, contraloria, elmartillo, agrario, dian); todas devuelven el mismo esquema
mercado/    anuncios de mercado (fincaraiz, tu360) y cálculo de medianas
common/     HTTP con pausas, normalización, esquema, ubicación (Nominatim)
run_all.py  corre fuentes, valida, quita duplicados por matrícula, ubica, calcula márgenes
config.yaml costos, municipios del alcance, parámetros de mercado
data/       remates.json/.csv, mercado.json, barrios.json, geocache.json, historial/
app/        mapa + tabla
```
