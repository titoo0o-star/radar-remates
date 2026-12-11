"""Lectura de la ficha de detalle de un inmueble para juzgarlo como inversor.

Saca de la página del portal lo que el listado no trae: estrato, año de construcción o
antigüedad, piso, una descripción corta y señales de alerta del texto (fallas
estructurales, sótano, invasión, cuota parte, etc.). Guarda en caché por URL.
"""
import html
import json
import re
import time
from datetime import date
from pathlib import Path

import requests

CACHE = Path(__file__).resolve().parent.parent / "data" / "cache" / "fichas.json"
CACHE_DIAS = 14
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# (patrón, etiqueta, gravedad) — gravedad: "grave" casi descarta, "riesgo" castiga
ALERTAS = [
    (r"fallas? estructural|da[ñn]os? estructural|riesgo estructural|reforzamiento", "fallas estructurales", "grave"),
    (r"demolici[oó]n|en ruina|ruinoso|amenaza ruina|inhabitable", "en ruina o para demoler", "grave"),
    (r"invadid|invasi[oó]n|poseedor", "invadido o con poseedores", "grave"),
    (r"cuota parte|derechos? de cuota|nuda propiedad|usufructo|porcentaje del inmueble", "no es el 100% de la propiedad", "grave"),
    (r"zona de alto riesgo|remoci[oó]n en masa|inundable", "zona de riesgo", "grave"),
    (r"s[oó]tano|semis[oó]tano", "sótano", "riesgo"),
    (r"mezzanine|mezanine|mezzanine", "con mezanine", "info"),
    (r"local interior|interior del|pasaje comercial|galer[ií]a comercial", "local interior o en pasaje", "riesgo"),
    (r"obra negra|obra gris|sin terminar|inconclus", "obra sin terminar", "riesgo"),
    (r"humedad|filtraci[oó]n|goteras|deterior", "humedad o deterioro", "riesgo"),
    (r"sin servicios|servicios suspendidos|sin contador", "sin servicios públicos", "riesgo"),
    (r"embargo vigente|litigio|proceso judicial en curso|medida cautelar", "litigio o embargo", "riesgo"),
    (r"arrendad|contrato de arrendamiento|arrendatario", "arrendado", "info"),
    (r"remodelad|excelente estado|buen estado", "buen estado según el portal", "bueno"),
]


PROPIO = re.compile(r"inmueble|apartamento|local|edific|[áa]rea (?:privada|construida)|piso|lote|fachada|"
                    r"habitaci|ba[ñn]o|parqueadero|garaje|construid|antig[üu]edad|estado|ocupad|arrend", re.I)
AJENO = re.compile(r"cookie|activos por colombia|sagrilaft|privacidad|nuestro|ofrecemos|brindamos|"
                   r"te invitamos|plataforma|portafolio|servicio|afianzad|consulte precio|vea las fotos|"
                   r"seg[uú]n el tipo de ocupaci|de existir", re.I)


def _texto(pagina: str) -> str:
    pagina = pagina.replace('\\"', '"')
    t = re.sub(r"\\u00([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), pagina)
    t = html.unescape(html.unescape(t))
    try:  # páginas en UTF-8 leídas como latin-1 (Davivienda)
        t2 = t.encode("latin-1").decode("utf-8")
        t = t2
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return t


def _primero(patrones, texto, conv=int):
    for p in patrones:
        m = re.search(p, texto, re.I | re.S)
        if m:
            try:
                return conv(m.group(1))
            except ValueError:
                continue
    return None


def analizar(pagina: str) -> dict:
    t = _texto(pagina)
    visible = re.sub(r"<script.*?</script>|<style.*?</style>", " ", t, flags=re.S | re.I)
    visible = re.sub(r"<[^>]+>", " ", visible)
    visible = re.sub(r"\s+", " ", visible)

    estrato = _primero([r'"estrato"\s*:\s*"?(\d)', r'"Estrato".{0,120}?"value":\[0,"(\d)"',
                        r'"Estrato".{0,80}?\["(\d)"\]', r"estrato\s*:?\s*(\d)\b"], t)
    anio = _primero([r'"ano_construccion"\s*:\s*"?(\d{4})', r"a[ñn]o de construcci[oó]n\s*:?\s*(\d{4})",
                     r"construid[oa] en (?:el a[ñn]o )?(\d{4})"], t)
    if anio is None:
        ant = _primero([r"antig[üu]edad (?:aproximada )?de \(?(\d{1,3})\)? a[ñn]os",
                        r"antig[üu]edad\s*:?\s*(\d{1,3}) a[ñn]os", r'"Antig[üu]edad".{0,120}?"value":\[0,"(\d{1,3})'], t)
        if ant is not None and ant < 120:
            anio = date.today().year - ant
    if anio is not None and not (1900 <= anio <= date.today().year + 1):
        anio = None
    piso = _primero([r'"piso"\s*:\s*"?(-?\d{1,2})\b',], t)
    if piso is None:
        ords = {"primer": 1, "segundo": 2, "tercer": 3, "cuarto": 4, "quinto": 5, "sexto": 6,
                "s[eé]ptimo": 7, "octavo": 8, "noveno": 9, "d[eé]cimo": 10}
        for palabra, n in ords.items():
            if re.search(rf"(?:en el|ubicad[oa] en el) {palabra}o? piso", visible, re.I):
                piso = n
                break
        if re.search(r"s[oó]tano", visible[:3000], re.I) and piso is None:
            piso = 0

    # solo el texto que habla del inmueble (las páginas traen mucho texto institucional)
    frases = re.split(r"(?<=[.;])\s+", visible)
    propias = []
    for fr in frases:
        if 30 < len(fr) < 900 and PROPIO.search(fr) and not AJENO.search(fr) and fr not in propias:
            propias.append(fr)
    meta = re.search(r'<meta (?:name|property)="(?:og:)?description" content="([^"]{20,})"', t)
    if meta and not AJENO.search(meta.group(1).split(",")[0]):
        propias.insert(0, meta.group(1))
    texto_inmueble = " ".join(propias)[:4000]
    desc = texto_inmueble[:900]

    alertas = []
    for patron, etiqueta, gravedad in ALERTAS:
        mm = re.search(patron, texto_inmueble, re.I)
        if mm:
            ctx = texto_inmueble[max(0, mm.start() - 90): mm.end() + 90]
            alertas.append({"alerta": etiqueta, "gravedad": gravedad, "contexto": ctx.strip()})
    if estrato is not None and not 1 <= int(estrato) <= 6:
        estrato = None  # Metrocuadrado marca los locales como "estrato 7" (= comercial)
    return {"estrato": estrato, "anio_construccion": anio, "piso": piso,
            "descripcion": desc, "alertas": alertas}


def _cargar_cache() -> dict:
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def leer_fichas(urls: list[str], pausa: float = 1.5) -> dict[str, dict]:
    """Devuelve {url: ficha}; usa la caché si la ficha tiene menos de CACHE_DIAS días."""
    cache, hoy, out = _cargar_cache(), date.today(), {}
    s = requests.Session()
    s.headers["User-Agent"] = UA
    for url in urls:
        c = cache.get(url)
        if c and (hoy - date.fromisoformat(c["fecha"])).days < CACHE_DIAS:
            out[url] = c
            continue
        try:
            r = s.get(url, timeout=40)
            r.raise_for_status()
            f = analizar(r.text)
        except Exception as e:  # una ficha caída no detiene el informe
            f = {"error": str(e)[:200]}
        f["fecha"] = hoy.isoformat()
        cache[url] = out[url] = f
        time.sleep(pausa)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return out
