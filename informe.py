"""Informe diario: candidatos para el top 10 de inmuebles para flipear.

Lee los datos publicados en la app (o un remates.json local), descarta lo que no sirve
para comprar ya (sin margen confiable, subasta vencida o muy cercana, precio sospechoso,
demasiado grande) y ordena por un puntaje que parte del margen neto y lo ajusta como lo
haría un inversor: ubicación (estrato, zonas difíciles, valor de la zona frente a la
ciudad), estado (antigüedad, piso del local, alertas en la ficha como fallas estructurales,
sótano o invasión) y ocupación. Lee la ficha de cada candidato fuerte (common/ficha.py).

Uso:
    python informe.py --n 25 > cand.json            # candidatos con datos de la ficha
    python informe.py --pagina cand.json eleccion.json  # llena informe/top5.html
"""
import argparse
import json
import re
import statistics
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from urllib.request import Request, urlopen

from common.ficha import leer_fichas

URL_DATOS = "https://titoo0o-star.github.io/radar-remates/data/remates.json"
ESTADO = Path(__file__).parent / "data" / "informes"

# castigos al puntaje (en puntos de margen neto)
CASTIGO = {
    "ocupado": 0.12,          # desalojo: tiempo y costo
    "sin_dato": 0.03,
    "ubicacion_ciudad": 0.04,  # no se sabe bien dónde está
    "mercado_ciudad": 0.06,   # referencia de mercado gruesa
    "pocos_comparables": 0.02,  # 5–9 comparables
    "por_alerta": 0.02,
}
MARGEN_SOSPECHOSO = 0.85
AREA_MAX = 1500          # m²: más grande ya no es un flip de una persona
PRECIO_MAX = 5_000_000_000
DIAS_MIN_SUBASTA = 4     # menos días no alcanzan para estudiar títulos y consignar


# Zonas que un inversor evita para flipear: inseguras, de baja demanda o muy comerciales
# populares (se revenden lento y con mucho descuento). Se buscan en dirección, barrio y ficha.
ZONAS_DIFICILES = [
    "los m[aá]rtires", "san victorino", "la favorita", "santa fe", "voto nacional", "la estanzuela",
    "ciudad bol[ií]var", "usme", "bosa", "san bernardo", "el bronx", "las cruces", "patio bonito",
    "barrio triste", "estaci[oó]n villa", "nikitown", "el hueco", "guayaquil", "moravia", "popular",
    "siloé", "el calvario", "sucre", "san nicol[aá]s", "rebolo", "la chinita", "nelson mandela",
    "el pozón", "olaya herrera", "bazurto", "el centro de cali",
]
ZONAS_RE = re.compile("|".join(ZONAS_DIFICILES), re.I)


def ajuste_ficha(f: dict, ficha: dict, zona: float | None) -> tuple[float, list[str], list[str]]:
    """Ajuste por ubicación y estado: (puntos, riesgos, a favor)."""
    p, contra, favor = 0.0, [], []
    texto = " ".join(str(x or "") for x in (f.get("barrio"), f.get("direccion"), ficha.get("descripcion")))
    mz = ZONAS_RE.search(texto)
    if mz:
        p -= 0.15; contra.append(f"zona difícil ({mz.group(0)})")
    est = ficha.get("estrato")
    if est is not None and not 1 <= est <= 6:
        est = ficha["estrato"] = None   # "estrato 7" en Metrocuadrado = uso comercial
    if est is not None:
        if est <= 2:
            p -= 0.10; contra.append(f"estrato {est}")
        elif est == 3:
            p -= 0.03
        elif est >= 5:
            p += 0.04; favor.append(f"estrato {est}")
    if zona is not None:  # precio/m² de la zona frente a la mediana de la ciudad
        if zona < 0.75:
            p -= 0.06; contra.append("zona más barata que el promedio de la ciudad")
        elif zona > 1.3:
            p += 0.04; favor.append("zona de las más valorizadas de la ciudad")
    anio = ficha.get("anio_construccion")
    if anio:
        edad = date.today().year - anio
        if edad > 45:
            p -= 0.05; contra.append(f"edificio de {edad} años")
        elif edad < 15:
            p += 0.02; favor.append(f"edificio de {edad} años")
    piso = ficha.get("piso")
    if f.get("tipo") == "local" and piso is not None and (piso < 1 or piso >= 2):
        p -= 0.06; contra.append("local en sótano" if piso < 1 else f"local en piso {piso}, sin vitrina a la calle")
    for a in ficha.get("alertas", []):
        if a["alerta"] == "sótano" and f.get("tipo") != "local":
            continue  # en apartamentos suele ser el garaje
        if a["gravedad"] == "grave":
            p -= 0.35; contra.append(a["alerta"].upper())
        elif a["gravedad"] == "riesgo":
            p -= 0.05; contra.append(a["alerta"])
        elif a["gravedad"] == "bueno":
            p += 0.02; favor.append(a["alerta"])
        elif a["alerta"] == "arrendado":
            favor.append("arrendado (renta mientras se vende)")
    return p, contra, favor  # más que esto casi siempre es un error de datos o de área


def cargar(origen: str | None) -> list[dict]:
    if origen:
        datos = json.loads(Path(origen).read_text(encoding="utf-8"))
    else:
        req = Request(URL_DATOS, headers={"User-Agent": "Mozilla/5.0 radar-remates"})
        with urlopen(req, timeout=60) as r:
            datos = json.load(r)
    filas = datos if isinstance(datos, list) else datos.get("inmuebles", [])
    from common.config import load_config
    excluir = load_config().get("excluir") or {}
    return [f for f in filas if f.get("id") not in excluir]


def puntaje(f: dict, hoy: date) -> tuple[float | None, list[str]]:
    """Devuelve (puntaje, motivos de descarte o riesgos)."""
    m, mn = f.get("margen_pct"), f.get("margen_neto_pct")
    if m is None or mn is None or not f.get("precio_compra") or not f.get("area_m2"):
        return None, ["sin margen"]
    if (f.get("comparables_n") or 0) < 5:
        return None, ["menos de 5 comparables"]
    if m > MARGEN_SOSPECHOSO:
        return None, ["margen sospechoso"]
    if (f.get("area_m2") or 0) > AREA_MAX or f["precio_compra"] > PRECIO_MAX:
        return None, ["demasiado grande para un flip"]
    fs = f.get("fecha_subasta")
    if fs and (datetime.strptime(fs, "%Y-%m-%d").date() - hoy).days < DIAS_MIN_SUBASTA:
        return None, ["subasta vencida o demasiado cercana"]
    riesgos, p = [], mn
    occ = f.get("estado_ocupacion")
    if occ in ("ocupado", "sin_dato"):
        p -= CASTIGO[occ]
        riesgos.append(occ)
    if f.get("precision_ubicacion") == "ciudad":
        p -= CASTIGO["ubicacion_ciudad"]
        riesgos.append("ubicación aproximada")
    if f.get("mercado_nivel") == "ciudad":
        p -= CASTIGO["mercado_ciudad"]
        riesgos.append("mercado de toda la ciudad")
    if f.get("comparables_n", 0) < 10:
        p -= CASTIGO["pocos_comparables"]
    alertas = [a for a in (f.get("revisar") or []) if "comparables" not in a]
    p -= CASTIGO["por_alerta"] * len(alertas)
    riesgos += alertas
    return round(p, 4), riesgos


def puntaje_pista(f: dict, zona: float | None) -> tuple[float | None, list[str]]:
    """Pistas sin precio publicado (sobre todo la SAE en "próxima venta").

    Sin precio no hay margen: lo que se puede juzgar es si vale la pena seguirlas
    (ubicación, tamaño de flip, ocupación, qué tan bien se conoce su valor de mercado).
    Puntaje de 0 a ~1; más alto = más interesante para pedir que la programen.
    """
    if not f.get("sin_precio"):
        return None, []
    vm, area = f.get("valor_mercado"), f.get("area_m2")
    if not vm or not area:
        return None, []
    if area > AREA_MAX or vm > PRECIO_MAX * 1.5 or area < 20:
        return None, []
    p, por = 0.5, []
    if zona is not None:
        p += max(-0.3, min(0.3, (zona - 1) * 0.6))
        if zona >= 1.2:
            por.append("zona de las más valorizadas de la ciudad")
    occ = f.get("estado_ocupacion")
    if occ == "desocupado":
        p += 0.15; por.append("desocupado")
    elif occ == "ocupado":
        p -= 0.15
    if 150_000_000 <= vm <= 1_500_000_000:
        p += 0.1; por.append("tamaño de flip")
    if f.get("precision_ubicacion") == "exacta":
        p += 0.05
    elif f.get("precision_ubicacion") == "ciudad":
        p -= 0.1
    if (f.get("comparables_n") or 0) >= 10 and f.get("mercado_nivel") != "ciudad":
        p += 0.05
    else:
        p -= 0.05
    if f.get("avaluo"):
        por.append("tiene avalúo publicado")
    return round(p, 4), por


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", help="remates.json local (por defecto, el publicado)")
    ap.add_argument("--n", type=int, default=20)
    args = ap.parse_args()

    hoy = date.today()
    filas = cargar(args.datos)
    # valor de la zona: precio/m² de mercado del inmueble frente a la mediana de su ciudad
    por_ciudad = defaultdict(list)
    for f in filas:
        if f.get("precio_m2_mercado"):
            por_ciudad[(f.get("area_metro") or f.get("ciudad"), f.get("tipo"))].append(f["precio_m2_mercado"])
    med = {k: statistics.median(v) for k, v in por_ciudad.items() if len(v) >= 3}

    candidatos = []
    for f in filas:
        p, riesgos = puntaje(f, hoy)
        if p is None:
            continue
        m = med.get((f.get("area_metro") or f.get("ciudad"), f.get("tipo")))
        zona = round(f["precio_m2_mercado"] / m, 2) if m else None
        candidatos.append({
            "puntaje": p, "riesgos": riesgos, "a_favor": [], "zona_vs_ciudad": zona,
            **{k: f.get(k) for k in (
                "id", "titulo", "tipo", "ciudad", "barrio", "direccion", "lat", "lon", "area_m2",
                "precio_compra", "precio_m2", "precio_m2_mercado", "margen_pct",
                "margen_neto_pct", "comparables_n", "mercado_nivel", "modalidad",
                "fecha_subasta", "estado_ocupacion", "precision_ubicacion", "nuevo",
                "primera_vista", "nota", "url")},
        })
    candidatos.sort(key=lambda c: -c["puntaje"])

    pistas = []
    for f in filas:
        m = med.get((f.get("area_metro") or f.get("ciudad"), f.get("tipo")))
        zona = round(f["precio_m2_mercado"] / m, 2) if m and f.get("precio_m2_mercado") else None
        p, por = puntaje_pista(f, zona)
        if p is None:
            continue
        pistas.append({
            "puntaje": p, "a_favor": por, "riesgos": [], "zona_vs_ciudad": zona,
            **{k: f.get(k) for k in (
                "id", "titulo", "tipo", "ciudad", "barrio", "direccion", "lat", "lon", "area_m2",
                "avaluo", "valor_mercado", "precio_estimado", "margen_estimado_pct",
                "precio_m2_mercado", "comparables_n", "mercado_nivel", "modalidad",
                "estado_ocupacion", "precision_ubicacion", "nuevo", "nota", "url")},
        })
    pistas.sort(key=lambda c: -c["puntaje"])
    pistas_rev = pistas[: max(10, args.n // 2)]
    fichas_p = leer_fichas([c["url"] for c in pistas_rev if c.get("url")])
    for c in pistas_rev:
        fi = fichas_p.get(c["url"], {})
        adj, contra, favor = ajuste_ficha(c, fi, None)
        c["puntaje"] = round(c["puntaje"] + adj, 4)
        c["riesgos"] += contra
        c["a_favor"] += favor
        c["ficha"] = {k: fi.get(k) for k in ("estrato", "anio_construccion", "piso", "descripcion", "alertas", "error")}
        if c.get("lat") is not None:
            c["street_view"] = f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={c['lat']},{c['lon']}"
            c["mapa"] = f"https://www.google.com/maps/search/?api=1&query={c['lat']},{c['lon']}"
    pistas_rev.sort(key=lambda c: -c["puntaje"])

    # la ficha de cada candidato fuerte: ubicación, estado y alertas escondidas
    revisar = candidatos[: args.n * 2]
    fichas = leer_fichas([c["url"] for c in revisar if c.get("url")])
    for c in revisar:
        fi = fichas.get(c["url"], {})
        adj, contra, favor = ajuste_ficha(c, fi, c["zona_vs_ciudad"])
        c["puntaje"] = round(c["puntaje"] + adj, 4)
        c["riesgos"] += contra
        c["a_favor"] += favor
        c["ficha"] = {k: fi.get(k) for k in ("estrato", "anio_construccion", "piso", "descripcion", "alertas", "error")}
    for c in candidatos:
        if c.get("lat") is not None:
            c["street_view"] = f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={c['lat']},{c['lon']}"
            c["mapa"] = f"https://www.google.com/maps/search/?api=1&query={c['lat']},{c['lon']}"
    candidatos = sorted(revisar, key=lambda c: -c["puntaje"]) + candidatos[len(revisar):]

    # top del informe anterior, para marcar qué cambió
    ESTADO.mkdir(parents=True, exist_ok=True)
    previos = sorted(ESTADO.glob("*.json"))
    anterior = [p for p in previos if p.stem < hoy.isoformat()]
    ids_previos = set(json.loads(anterior[-1].read_text())["top"]) if anterior else set()
    for c in candidatos:
        c["en_informe_anterior"] = c["id"] in ids_previos

    salida = {
        "fecha": hoy.isoformat(),
        "total_inmuebles": len(filas),
        "fecha_datos": max((f.get("fecha_scrapeo") or "") for f in filas) if filas else None,
        "candidatos_validos": len(candidatos),
        "informe_anterior": anterior[-1].stem if anterior else None,
        "candidatos": candidatos[: args.n],
        "pistas_total": len(pistas),
        "pistas": pistas_rev,
    }
    json.dump(salida, sys.stdout, ensure_ascii=False, indent=1)
    print()


def guardar_top(ids: list[str]) -> None:
    """Registra el top 5 elegido hoy (lo usa el informe de mañana)."""
    ESTADO.mkdir(parents=True, exist_ok=True)
    (ESTADO / f"{date.today().isoformat()}.json").write_text(json.dumps({"top": ids}))




def armar_pagina(candidatos_json: str, eleccion_json: str,
                 pagina: str = str(Path(__file__).parent / "informe" / "top5.html")) -> None:
    """Llena informe/top5.html con la elección del día.

    eleccion_json: {"fecha_texto", "top": [{"id", "n", "por", "alerta"?}],
                    "descartados": [{"n", "por", "url"?}], "notas": [html, ...]}
    Los números (precio, m², márgenes, estrato, enlaces) salen de candidatos_json.
    """
    import re as _re
    cand = json.loads(Path(candidatos_json).read_text(encoding="utf-8"))
    eleg = json.loads(Path(eleccion_json).read_text(encoding="utf-8"))
    por_id = {c["id"]: c for c in cand["candidatos"]}
    MOD = {"subasta": "Subasta", "puja_electronica": "Puja electrónica", "venta_directa": "Venta directa"}
    OCU = {"ocupado": "Ocupado", "desocupado": "Desocupado", "sin_dato": "Ocupación sin dato"}
    MESES_LARGOS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                    "septiembre", "octubre", "noviembre", "diciembre"]
    MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
    top = []
    for e in eleg["top"]:
        c = por_id[e["id"]]
        fi = c.get("ficha") or {}
        fs = c.get("fecha_subasta")
        top.append({
            "n": e["n"], "ciudad": c["ciudad"], "fuente": c["id"].split(":")[0].upper()
            .replace("BANCOLOMBIA", "Bancolombia").replace("DAVIVIENDA", "Davivienda").replace("RAMA", "Rama Judicial"),
            "modalidad": MOD.get(c["modalidad"], c["modalidad"]),
            "fecha": f"{int(fs[8:])} {MES[int(fs[5:7]) - 1]}" if fs else None,
            "dir": e.get("dir") or c.get("direccion") or c.get("barrio") or "",
            "area": c["area_m2"], "precio": c["precio_compra"], "pm2": c["precio_m2"],
            "mercado": c["precio_m2_mercado"], "margen": c["margen_pct"], "neto": c["margen_neto_pct"],
            "comp": c["comparables_n"], "ocup": OCU.get(c["estado_ocupacion"], c["estado_ocupacion"]),
            "nuevo": bool(c.get("nuevo")) or not c.get("en_informe_anterior", True),
            "alerta": e.get("alerta"), "por": e["por"],
            "estrato": fi.get("estrato"), "anio": fi.get("anio_construccion"), "piso": fi.get("piso"),
            "favor": c.get("a_favor", []),
            "contra": [r for r in c.get("riesgos", []) if r not in ("sin_dato", "ocupado")],
            "url": c["url"], "sv": c.get("street_view"), "mapa": c.get("mapa"),
        })
    pist_id = {c["id"]: c for c in cand.get("pistas", [])}
    pistas = []
    for e in eleg.get("pistas", []):
        c = pist_id.get(e["id"])
        if not c:
            continue
        fi = c.get("ficha") or {}
        pistas.append({
            "n": e["n"], "ciudad": c["ciudad"], "fuente": c["id"].split(":")[0].upper(),
            "dir": e.get("dir") or c.get("direccion") or c.get("barrio") or "",
            "area": c["area_m2"], "vm": c.get("valor_mercado"), "mercado": c.get("precio_m2_mercado"),
            "estim": c.get("precio_estimado"), "ocup": OCU.get(c["estado_ocupacion"], c["estado_ocupacion"]),
            "estrato": fi.get("estrato"), "por": e["por"], "url": c["url"],
            "sv": c.get("street_view"), "mapa": c.get("mapa"),
        })
    datos = {
        "pistas": pistas, "pistasTotal": cand.get("pistas_total", 0),
        "fecha": cand["fecha"], "fechaTexto": eleg["fecha_texto"],
        "datos": (lambda d: f"{int(d[8:])} de {MESES_LARGOS[int(d[5:7]) - 1]}" if d else "")(cand.get("fecha_datos")),
        "total": cand["total_inmuebles"], "validos": cand["candidatos_validos"], "top": top,
        "descartados": eleg.get("descartados", []), "notas": eleg.get("notas", []),
    }
    html_ = Path(pagina).read_text(encoding="utf-8")
    bloque = json.dumps(datos, ensure_ascii=False, indent=1).replace("</", "<\\/")
    html_ = _re.sub(r"/\*DATOS\*/.*?/\*FIN\*/", lambda m: "/*DATOS*/" + bloque + "/*FIN*/", html_, flags=_re.S)
    Path(pagina).write_text(html_, encoding="utf-8")
    guardar_top([e["id"] for e in eleg["top"]])


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--guardar":
        guardar_top(sys.argv[2:])
    elif len(sys.argv) > 3 and sys.argv[1] == "--pagina":
        armar_pagina(sys.argv[2], sys.argv[3])  # python informe.py --pagina cand.json eleccion.json
    else:
        main()
