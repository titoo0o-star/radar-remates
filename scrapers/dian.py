"""DIAN — Remates virtuales (https://rematesvirtuales.dian.gov.co).

Remates de bienes embargados en cobro coactivo. El portal es una app Angular que, sin
registro, entra como "invitado": manda al API unas credenciales de invitado ya cifradas
(las mismas para todo el público) y recibe un token. Con ese token:
    GET /remate-virtual/api/v1/revautos/list/count          -> número de autos de remate
    GET /remate-virtual/api/v1/revautos/list/{pagina}/{n}    -> autos con sus bienes (página desde 0)
Cada auto trae la base de licitación (70% del avalúo, es la postura mínima), el avalúo, la
fecha de la audiencia y los bienes (tipo, municipio, dirección, matrícula, % de propiedad).

Inventario pequeño y rotativo (~15 autos, casi todos casas, lotes y parqueaderos): la fuente
suele traer 0–3 filas del alcance, pero vale la pena revisarla cada semana.
"""
import logging
import re

from common.avisos import area_m2
from common.esquema import fila
from common.normalizar import a_entero, matricula, tipo_inmueble, ubicar_municipio

log = logging.getLogger("dian")

BASE = "https://rematesvirtuales.dian.gov.co"
API = BASE + "/remate-virtual/api"
# Credenciales públicas de invitado que el propio portal envía (ya cifradas por su frontend)
INVITADO = {"usernameOrEmail": "EnEtldJjmen8BQk8XlbS6Ua5f7W3MhQ5lMmOEnIWyxM=",
            "password": "JWG4oaaul1oX+fxYdUDO/r7HPcxjwMPnRDHfgf2oy5I="}
POR_PAGINA = 20

_NO_VIVIENDA = re.compile(r"\b(parqueadero|garaje|cuarto [uú]til|dep[oó]sito|bodega|lote|finca)\b", re.I)
_LOCAL = re.compile(r"\blocal(?:es)?(?: comercial)?\b", re.I)


def _tipo(b: dict) -> str | None:
    desc = b.get("descripcionBien") or ""
    t = tipo_inmueble(((b.get("idTipoInmueble") or {}).get("descripcion")))
    if t == "apartamento" and not _NO_VIVIENDA.search(desc[:200]):
        return t
    if _LOCAL.search(desc) and not _NO_VIVIENDA.search(desc[:200]):
        return "local"
    if t == "apartamento" and re.search(r"\bapartamento\b", desc, re.I):
        return t
    return None


def _fecha(a: dict) -> str | None:
    fechas = sorted(x.get("fechaAudiencia") for x in (a.get("revAudiencias") or []) if x.get("fechaAudiencia"))
    return fechas[-1][:10] if fechas else None


def _filas(a: dict) -> list[dict]:
    bienes = [b for b in (a.get("revBienes") or [])
              if ((b.get("idTipoBien") or {}).get("descripcion") or "").lower() == "inmueble"]
    if len(bienes) != 1:   # lotes de varios bienes: la base es conjunta, no se puede repartir
        return []
    b = bienes[0]
    tipo = _tipo(b)
    if not tipo:
        return []
    if (b.get("porcentajePropiedad") or 100) < 100:   # cuota parte: no se puede flipear
        return []
    u = ubicar_municipio((b.get("idMunicipio") or {}).get("nombreMunicipio"),
                         (b.get("idDepartamento") or {}).get("nombreDepartamento"))
    if not u:
        return []
    ciudad, departamento, area_metro = u
    desc = b.get("descripcionBien") or a.get("descripcionAuto") or ""
    area = area_m2(desc)
    if area and area < 12:
        return []
    return [fila(
        "dian", a.get("nroAuto") or a["idAuto"],
        matricula=matricula(b.get("identificacionBien")),
        titulo=f"{tipo.capitalize()} en remate DIAN — {(b.get('direccion') or '')[:60]}".strip(" —"),
        tipo=tipo, ciudad=ciudad, departamento=departamento, area_metro=area_metro,
        direccion=b.get("direccion"), area_m2=area,
        precio_compra=a_entero(a.get("valorTotalBaseLicitacion")),
        avaluo=a_entero(a.get("valorTotalAvaluos")),
        modalidad="subasta", remate_judicial=True,   # remate en cobro coactivo: paga impuesto de remate
        fecha_subasta=_fecha(a),
        nota=f"Remate DIAN ({a.get('direccionSeccional')}). Consignar {a.get('porcentajePostura')}% "
             f"(${a_entero(a.get('valorPostura')):,}) para participar".replace(",", "."),
        url=BASE + "/",
    )]


def scrape(http, cfg, limite: int | None = None) -> list[dict]:
    tok = http.post(API + "/auth/signin", json=INVITADO).json().get("accessToken")
    if not tok:
        raise RuntimeError("el portal no entregó token de invitado")
    h = {"Authorization": "Bearer " + tok}
    total = int(http.get(API + "/v1/revautos/list/count", headers=h).json())
    filas, n_autos = [], 0
    # La ruta es list/{página}/{tamaño}: la página empieza en 0 y una página vacía responde 204
    for pagina in range(0, -(-total // POR_PAGINA)):
        r = http.get(f"{API}/v1/revautos/list/{pagina}/{POR_PAGINA}", headers=h)
        autos = r.json() if r.content else []
        for a in autos or []:
            n_autos += 1
            filas += _filas(a)
            if limite and len(filas) >= limite:
                return filas[:limite]
    if total and not n_autos:
        raise RuntimeError(f"el portal anuncia {total} remates pero no devolvió ninguno")
    log.info("DIAN: %d remates publicados, %d apartamentos y locales en el alcance", total, len(filas))
    return filas
