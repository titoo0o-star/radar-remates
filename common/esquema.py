"""Esquema común de salida. Todos los scrapers devuelven dicts con estos campos."""
import re
from datetime import date

CAMPOS = [
    "id", "fuente", "codigo", "matricula", "titulo", "tipo",
    "ciudad", "departamento", "barrio", "area_metro", "direccion",
    "lat", "lon", "precision_ubicacion",
    "area_m2", "precio_compra", "precio_m2",
    "precio_m2_mercado", "margen_pct", "margen_neto_pct", "comparables_n", "mercado_nivel",
    "revisar", "nota", "avaluo", "modalidad", "remate_judicial", "fecha_subasta", "estado_ocupacion",
    "url", "fecha_scrapeo", "primera_vista", "nuevo",
    "sin_precio", "valor_mercado", "precio_estimado", "margen_estimado_pct",
]
# Campos extra frente al esquema pedido:
#   area_metro      -> área metropolitana (selector de ciudad de la app)
#   margen_neto_pct -> margen después de costos (config.yaml)
#   mercado_nivel   -> 'barrio' o 'ciudad' (si el barrio tenía < 5 anuncios)
#   remate_judicial -> True solo en remates judiciales (aplica impuesto_remate)
#   revisar         -> motivos para desconfiar del margen (pocos comparables, tamaño atípico…)
#   nota            -> aviso de la fuente (p. ej. remate judicial sin precio publicado)
#   primera_vista   -> fecha en que el inmueble apareció por primera vez
#   nuevo           -> apareció en la última semana (comparado con la corrida anterior)
#   sin_precio      -> anunciado por la fuente pero aún sin precio publicado (p. ej. SAE
#                      "próxima venta"). Se guarda como pista: puede ser una oportunidad que
#                      nadie mira porque no tiene precio.
#   valor_mercado   -> área × mediana del m² de mercado (lo que valdría remodelado y vendido)
#   precio_estimado -> estimación del precio de salida para los sin_precio: avalúo × la
#                      relación precio/avalúo típica de la misma fuente (ver mercado/referencia.py)
#   margen_estimado_pct -> margen frente al mercado con el precio estimado (no entra al ranking)

TIPOS = {"apartamento", "local"}
# Fuentes cuyas filas valen como "pista" aunque el aviso no publique el precio
SIN_PRECIO_OK = {"rama"}
MODALIDADES = {"subasta", "puja_electronica", "venta_directa"}
OCUPACION = {"ocupado", "desocupado", "sin_dato"}
PRECISION = {"exacta", "barrio", "ciudad", None}


def fila(fuente: str, codigo: str, **kw) -> dict:
    r = {c: None for c in CAMPOS}
    r.update(fuente=fuente, codigo=str(codigo), id=f"{fuente}:{codigo}",
             comparables_n=0, estado_ocupacion="sin_dato", remate_judicial=False,
             fecha_scrapeo=date.today().isoformat())
    r.update(kw)
    if r["area_m2"] and r["precio_compra"]:
        r["precio_m2"] = int(round(r["precio_compra"] / r["area_m2"]))
    return r


def validar(r: dict) -> list[str]:
    """Lista de problemas (vacía si la fila es válida para guardarse)."""
    p = []
    if r.get("tipo") not in TIPOS:
        p.append(f"tipo inválido {r.get('tipo')!r}")
    if r.get("modalidad") not in MODALIDADES:
        p.append(f"modalidad inválida {r.get('modalidad')!r}")
    if r.get("estado_ocupacion") not in OCUPACION:
        p.append("estado_ocupacion inválido")
    if not r.get("ciudad"):
        p.append("sin ciudad")
    if not isinstance(r.get("precio_compra"), int) or r["precio_compra"] <= 0:
        if r.get("fuente") not in SIN_PRECIO_OK and not r.get("sin_precio"):
            p.append("sin precio_compra")
    if not r.get("url"):
        p.append("sin url")
    # Garajes, parqueaderos y cuartos útiles que el portal etiqueta como apartamento o local
    if r.get("area_m2") and r["area_m2"] < 12:
        p.append(f"área de {r['area_m2']} m²: garaje, depósito o cuarto útil")
    t = f"{r.get('titulo') or ''} {r.get('direccion') or ''}".upper()
    if _SOLO_GARAJE.search(t) and not _VIVIENDA.search(t):
        p.append("es un garaje o parqueadero")
    return p


_SOLO_GARAJE = re.compile(r"\b(?:GARAJE|PARQUEADERO|PARQUEO)\s+(?:N[O°.]?\s*)?\d")
_VIVIENDA = re.compile(r"\b(?:AP|APTO|APARTAMENTO|LC|LOCAL|OFICINA|OF)\b\.?\s*[A-Z]?-?\d|\bAPARTAMENTO\b|\bLOCAL\b|\bAPTO\b")
