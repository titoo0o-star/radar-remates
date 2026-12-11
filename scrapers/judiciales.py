"""Remates judiciales de todos los acreedores publicados en rematesjudiciales.click.

El sitio (WordPress) expone sus avisos en la API pública /wp-json/wp/v2/posts. Sin membresía
solo se ve un resumen: tipo de bien, ciudad, base de licitación, fecha, a veces el avalúo y el
conjunto o la localidad. Solo se usa esa parte pública. No se publica el área, así que estas
filas no tienen margen: entran como remates con precio para revisar a mano (la nota lo dice).

Los avisos con la etiqueta de BBVA los trae scrapers/bbva.py; aquí se omiten para no duplicar.
"""
import html
import logging
import re
from datetime import date

from common.avisos import fecha_es, municipio_en
from common.esquema import fila
from common.normalizar import a_entero, tipo_inmueble, ubicar_municipio

log = logging.getLogger("judiciales")

API = "https://rematesjudiciales.click/wp-json/wp/v2/posts"
TAG_BBVA = 57
MAX_PAGINAS = 30
NOTA = ("Remate judicial publicado en rematesjudiciales.click. El área, la dirección exacta y el juzgado "
        "no son públicos en ese sitio: hay que consultar el aviso de remate (o la membresía del sitio) "
        "antes de ofertar. Sin área no se calcula el margen.")


def _texto(h: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h or ""))).strip()


def _posts(http):
    for page in range(1, MAX_PAGINAS + 1):
        try:
            r = http.get(API, params={"per_page": 100, "page": page,
                                      "_fields": "id,date,link,title,content,tags"})
            datos = r.json()
        except Exception:
            break  # pasada la última página la API responde 400
        if not datos:
            break
        yield from datos
        if len(datos) < 100:
            break


def _fila(p: dict) -> dict | None:
    if TAG_BBVA in (p.get("tags") or []):
        return None
    t = _texto(p["title"]["rendered"])
    todo = _texto(p["content"]["rendered"]).split("Leer más")[0]
    pub = todo.split("Adquiere tu membresía")[0].strip()
    tipo = tipo_inmueble(t.split(" en ")[0])
    if not tipo:
        m = re.search(r"(?i)remate judicial de (?:un|una)\s+(apartamento|local(?: comercial)?)\b", pub)
        tipo = tipo_inmueble(m.group(1)) if m else None
    if not tipo:
        return None
    m = re.search(r"\ben\s+(.+?)(?:,?\s+Base\b|\.\s|$)", t, re.I)
    partes = [x.strip(" .") for x in (m.group(1) if m else "").split(",")]
    u = ubicar_municipio(re.sub(r"(?i)\s*d\.?\s*c\.?$", "", partes[0]), partes[1] if len(partes) > 1 else None) \
        or municipio_en(t)
    if not u:
        return None
    ciudad, departamento, area_metro = u
    base = re.search(r"(?i)base\s+licitaci[oó]n\s*\$\s*([\d.,]+)", t)
    precio = a_entero(base.group(1)) if base else None
    fe = re.search(r"(?i)\bel\s+(\d{1,2}\s+de\s+[a-záéíóú]+\s+de\s+\d{4})", t)
    fecha = fecha_es(fe.group(1)) if fe else None
    if not precio or not fecha or fecha < date.today().isoformat():
        return None
    av = re.search(r"(?i)aval[uú]o\s*:?\s*\$\s*([\d.,]{6,})", todo)
    NOMBRE = r"[A-ZÁÉÍÓÚÑ0-9][\wáéíóúñ]*(?:\s+(?:de\s+|del\s+|la\s+)?[A-ZÁÉÍÓÚÑ0-9][\wáéíóúñ]*){0,4}"
    barrio = re.search(r"\b(?:[Ll]ocalidad|[Bb]arrio|[Ss]ector)\s+(?:de\s+)?(" + NOMBRE + ")", pub)
    conj = re.search(r"\b((?:[Cc]onjunto|[Ee]dificio|[Aa]grupaci[oó]n)\s+(?:[Rr]esidencial\s+|[Cc]errado\s+)?" + NOMBRE + ")", pub)
    return fila(
        "judiciales", str(p["id"]), titulo=t[:120], tipo=tipo,
        ciudad=ciudad, departamento=departamento, area_metro=area_metro,
        barrio=barrio.group(1) if barrio else None,
        direccion=f"{conj.group(1)}, {ciudad}" if conj else None,
        precio_compra=precio, avaluo=a_entero(av.group(1)) if av else None,
        modalidad="subasta", remate_judicial=True, fecha_subasta=fecha,
        nota=NOTA + (" Resumen: " + pub[:300] if pub else ""), url=p["link"],
    )


def scrape(http, cfg, limite: int | None = None) -> list[dict]:
    filas, n = [], 0
    for p in _posts(http):
        n += 1
        r = _fila(p)
        if r:
            filas.append(r)
            if limite and len(filas) >= limite:
                break
    log.info("judiciales: %d avisos revisados, %d apartamentos/locales en el alcance con subasta pendiente", n, len(filas))
    return filas
