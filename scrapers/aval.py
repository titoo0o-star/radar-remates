"""Aval Inmobiliario — inmuebles de Banco de Bogotá, Occidente, Popular, AV Villas y Corficolombiana.

El portal (https://www.metrocuadrado.com/metroferias/inmuebles-aval) es una "feria" de
Metrocuadrado. Su buscador llama a un API JSON público:
    GET /metroferias/api/core/rest-search/search?size=50&from=N&metrofair=inmuebles-aval
que devuelve precio, áreas, estrato, coordenadas y una descripción ("comment") con la
dirección, la antigüedad y si está ocupado. No hace falta abrir cada ficha.

Modalidad: venta directa por oferta en línea (precio publicado = precio de venta).
"""
import logging
import re

from common.esquema import fila
from common.normalizar import a_entero, a_float, limpiar_barrio, tipo_inmueble, ubicar_municipio

log = logging.getLogger("aval")

BASE = "https://www.metrocuadrado.com"
API = BASE + "/metroferias/api/core/rest-search/search"
FERIA = "inmuebles-aval"
POR_PAGINA = 50

_DIR = re.compile(
    r"((?:Avenida|Av\.?|Calle|Cl\.?|Carrera|Cra\.?|Kr\.?|Transversal|Tv\.?|Diagonal|Dg\.?|Autopista|"
    r"Circular|Vía|Via)\s+[\w ]{1,25}?\s*(?:No\.?|N°|#|Nº)\s*[\w\-–\s]{1,15}\d)", re.I)


_EDIF = re.compile(r"(?:Edificio|Conjunto(?: Residencial)?|Agrupaci[oó]n de Vivienda|Centro Comercial|Torre)\s+"
                   r"[A-ZÁÉÍÓÚÑ0-9][\w.ÁÉÍÓÚÑáéíóúñ]*(?:\s+(?:[A-ZÁÉÍÓÚÑ0-9][\w.ÁÉÍÓÚÑáéíóúñ]*|de|del|la|las|los|P\.H\.))*")


def _ocupacion(texto: str) -> str:
    t = texto.lower()
    if re.search(r"\bdesocupad", t):
        return "desocupado"
    if re.search(r"\b(ocupad|arrendad|habitad)", t):
        return "ocupado"
    return "sin_dato"


def _fila(x: dict) -> dict | None:
    tipo = tipo_inmueble((x.get("mtipoinmueble") or {}).get("nombre"))
    if not tipo:
        return None
    u = ubicar_municipio((x.get("mciudad") or {}).get("nombre"))
    if not u:
        return None
    ciudad, departamento, area_metro = u
    texto = x.get("comment") or ""
    # Cuotas parciales o derechos no se pueden flipear
    if re.search(r"cuota parte|derechos? de cuota|nuda propiedad|\d{1,2}(?:[.,]\d+)? ?% del inmueble", texto, re.I):
        return None

    loc = x.get("localizacion") or {}
    lat, lon = a_float(loc.get("lat")), a_float(loc.get("lon"))
    if not (lat and lon and -5 < lat < 14 and -82 < lon < -66):
        lat = lon = None
    aprox = (x.get("ubicacionaproximada") or "").upper() == "S"

    m = _DIR.search(texto)
    direccion = m.group(1).strip(" ,.") if m else None
    if not direccion:  # muchas fichas solo nombran el edificio o el centro comercial
        e = _EDIF.search(texto)
        direccion = e.group(0).strip(" ,.") if e else None
    area = a_float(x.get("mareac")) or a_float(x.get("marea")) or a_float(x.get("areaprivada"))
    est = x.get("estrato")
    nota = f"Estrato {est}" if isinstance(est, int) and 1 <= est <= 6 else None
    return fila(
        "aval", x["midinmueble"],
        titulo=x.get("title"), tipo=tipo, ciudad=ciudad, departamento=departamento,
        area_metro=area_metro, barrio=limpiar_barrio(x.get("mnombrecomunbarrio") or x.get("mbarrio")),
        direccion=direccion, lat=lat, lon=lon,
        precision_ubicacion=("barrio" if aprox else "exacta") if lat else None,
        area_m2=area or None, precio_compra=a_entero(x.get("mvalorventa")),
        modalidad="venta_directa", estado_ocupacion=_ocupacion(texto), nota=nota,
        url=BASE + "/metroferias/" + FERIA + (x.get("link") or ""),
    )


def scrape(http, cfg, limite: int | None = None) -> list[dict]:
    filas, desde, total = [], 0, None
    while total is None or desde < total:
        r = http.get(API, params={"size": POR_PAGINA, "from": desde, "metrofair": FERIA},
                     headers={"Content-Type": "application/json"})
        j = r.json()
        total = j.get("totalHits") or 0
        res = j.get("results") or []
        if not res:
            break
        for x in res:
            f = _fila(x)
            if f:
                filas.append(f)
                if limite and len(filas) >= limite:
                    return filas
        desde += POR_PAGINA
    log.info("Aval Inmobiliario: %s inmuebles en el portal, %d apartamentos y locales en el alcance",
             total, len(filas))
    return filas
