"""Modelo de proceso simulado: de parámetros + estado térmico a resultado de pieza."""
import yaml
from pathlib import Path

CONFIG = Path(__file__).parent.parent / "config" / "proceso_modelo.yaml"


def cargar(path=CONFIG):
    return yaml.safe_load(Path(path).read_text())


def evaluar(parametros, termico=None, modelo=None):
    """Devuelve {'resultado': 'ok'|'defecto', 'tipo_defecto', 'severidad', 'causas': [...]}.
    `termico` = análisis de la termografía previa (delta_t_zonas_c, desviacion_objetivo_c)."""
    m = modelo or cargar()
    causas = []   # (defecto, magnitud relativa de la desviación, descripción)
    for r in m["defectos"]:
        v = parametros.get(r["param"])
        if v is None:
            continue
        if "min" in r and v < r["min"]:
            causas.append((r["defecto"], (r["min"] - v) / r["min"], f"{r['param']}={v} < {r['min']}"))
        if "max" in r and v > r["max"]:
            causas.append((r["defecto"], (v - r["max"]) / r["max"], f"{r['param']}={v} > {r['max']}"))
    t = m["termico"]
    if termico:
        dt, dev = termico.get("delta_t_zonas_c", 0), termico.get("desviacion_objetivo_c", 0)
        if dt > t["delta_t_lineas_union_c"]:
            causas.append(("lineas_de_union", (dt - t["delta_t_lineas_union_c"]) / 10 + 0.2, f"ΔT molde {dt} °C"))
        elif dt > t["delta_t_deformacion_c"]:
            causas.append(("deformacion", (dt - t["delta_t_deformacion_c"]) / 10 + 0.2, f"ΔT molde {dt} °C"))
        if -dev > t["frio_objetivo_c"]:
            causas.append(("pieza_incompleta", (-dev - t["frio_objetivo_c"]) / 20 + 0.2, f"molde {-dev} °C bajo objetivo"))
    if not causas:
        return {"resultado": "ok", "causas": []}
    principal = max(causas, key=lambda c: c[1])
    sev = "grave" if principal[1] > 0.25 else "media" if principal[1] > 0.1 else "leve"
    return {"resultado": "defecto", "tipo_defecto": principal[0], "severidad": sev,
            "causas": [c[2] for c in causas]}
