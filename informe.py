"""Informe diario: candidatos para el top 5 de inmuebles para flipear.

Lee los datos publicados en la app (o un remates.json local), descarta lo que no sirve
para comprar ya (sin margen confiable, subasta vencida, precio sospechoso) y ordena por un
puntaje que parte del margen neto y castiga los riesgos. Imprime los mejores candidatos en
JSON para que el informe final (con comentarios) se arme a partir de ellos.

Uso:
    python informe.py                      # datos publicados en GitHub Pages
    python informe.py --datos data/remates.json --n 15
"""
import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.request import Request, urlopen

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
MARGEN_SOSPECHOSO = 0.85  # más que esto casi siempre es un error de datos o de área


def cargar(origen: str | None) -> list[dict]:
    if origen:
        datos = json.loads(Path(origen).read_text(encoding="utf-8"))
    else:
        req = Request(URL_DATOS, headers={"User-Agent": "Mozilla/5.0 radar-remates"})
        with urlopen(req, timeout=60) as r:
            datos = json.load(r)
    return datos if isinstance(datos, list) else datos.get("inmuebles", [])


def puntaje(f: dict, hoy: date) -> tuple[float | None, list[str]]:
    """Devuelve (puntaje, motivos de descarte o riesgos)."""
    m, mn = f.get("margen_pct"), f.get("margen_neto_pct")
    if m is None or mn is None or not f.get("precio_compra") or not f.get("area_m2"):
        return None, ["sin margen"]
    if (f.get("comparables_n") or 0) < 5:
        return None, ["menos de 5 comparables"]
    if m > MARGEN_SOSPECHOSO:
        return None, ["margen sospechoso"]
    fs = f.get("fecha_subasta")
    if fs and datetime.strptime(fs, "%Y-%m-%d").date() < hoy:
        return None, ["subasta vencida"]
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", help="remates.json local (por defecto, el publicado)")
    ap.add_argument("--n", type=int, default=15)
    args = ap.parse_args()

    hoy = date.today()
    filas = cargar(args.datos)
    candidatos = []
    for f in filas:
        p, riesgos = puntaje(f, hoy)
        if p is None:
            continue
        candidatos.append({
            "puntaje": p, "riesgos": riesgos,
            **{k: f.get(k) for k in (
                "id", "titulo", "tipo", "ciudad", "barrio", "direccion", "area_m2",
                "precio_compra", "precio_m2", "precio_m2_mercado", "margen_pct",
                "margen_neto_pct", "comparables_n", "mercado_nivel", "modalidad",
                "fecha_subasta", "estado_ocupacion", "precision_ubicacion", "nuevo",
                "primera_vista", "nota", "url")},
        })
    candidatos.sort(key=lambda c: -c["puntaje"])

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
    }
    json.dump(salida, sys.stdout, ensure_ascii=False, indent=1)
    print()


def guardar_top(ids: list[str]) -> None:
    """Registra el top 5 elegido hoy (lo usa el informe de mañana)."""
    ESTADO.mkdir(parents=True, exist_ok=True)
    (ESTADO / f"{date.today().isoformat()}.json").write_text(json.dumps({"top": ids}))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--guardar":
        guardar_top(sys.argv[2:])
    else:
        main()
