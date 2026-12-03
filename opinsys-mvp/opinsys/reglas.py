"""Motor de reglas (sistema experto v0). Solo sugiere; todo ajuste dentro de márgenes seguros y de a uno."""
import yaml
from pathlib import Path

CONFIG = Path(__file__).parent.parent / "config" / "reglas.yaml"


def cargar(path=CONFIG):
    return yaml.safe_load(Path(path).read_text())


def diagnostico_termico(a, umbral_dt=5.0, umbral_obj=8.0):
    """Clasifica el termograma: apto | frio_general | zona_fria | gradiente | punto_caliente."""
    if a["veredicto"] == "apto":
        return "apto", []
    frias = [z["nombre"] for z in a["zonas"] if z["estado"] == "fria"]
    calientes = [z["nombre"] for z in a["zonas"] if z["estado"] == "caliente"]
    if a["desviacion_objetivo_c"] < -umbral_obj and a["delta_t_zonas_c"] <= umbral_dt:
        return "frio_general", []
    lados = lambda ns: {n.split("-", 1)[1].split("-")[0] for n in ns}   # izquierda/centro/derecha
    if frias and calientes and lados(frias).isdisjoint(lados(calientes)) and a["delta_t_zonas_c"] > umbral_dt:
        return "gradiente", frias + calientes
    if calientes and not frias:
        return "punto_caliente", calientes
    if frias:
        muy_extensa = len(lados(frias)) >= 3 or (a["delta_t_zonas_c"] > 8 and len(frias) >= 4)
        return ("gradiente" if muy_extensa else "zona_fria"), frias
    return ("frio_general" if a["desviacion_objetivo_c"] < 0 else "zona_fria"), []


def recomendar_termica(analisis, cfg=None):
    cfg = cfg or cargar()
    diag, zonas = diagnostico_termico(analisis)
    if diag == "apto":
        return []
    texto = cfg["termicas"][diag]["texto"].format(
        delta=abs(analisis["desviacion_objetivo_c"]), objetivo=analisis["objetivo_c"],
        zonas=", ".join(zonas) or "varias zonas", dt=analisis["delta_t_zonas_c"])
    return [{"tipo": "revision", "regla_id": f"T-{diag}", "diagnostico": diag, "justificacion": texto,
             "confianza": "media", "solo_lectura": True}]


def recomendar_ajuste(defecto, parametros, analisis_termico=None, cfg=None):
    """Sugiere UN cambio principal (más alternativas). Si el molde no estaba apto y el defecto
    tiene causa térmica probable, primero se recomienda corregir la térmica."""
    cfg = cfg or cargar()
    recs = []
    if (analisis_termico and analisis_termico["veredicto"] != "apto"
            and defecto in cfg["defectos_con_causa_termica"]):
        recs += recomendar_termica(analisis_termico, cfg)
        recs[0]["justificacion"] = ("Causa probable térmica (el molde no estaba apto al disparar). "
                                    "No tocar parámetros todavía. " + recs[0]["justificacion"])
    candidatos = []
    for orden, c in enumerate(cfg["defectos"].get(defecto, [])):
        m = cfg["margenes_seguros"][c["param"]]
        v = parametros.get(c["param"])
        if v is None:
            continue
        paso = v * m["paso_max_pct"] / 100.0
        nuevo = min(max(v + c["sentido"] * paso, m["min"]), m["max"])
        if abs(nuevo - v) < 1e-9:
            continue   # ya en el límite seguro de ese parámetro
        pos = (v - m["min"]) / (m["max"] - m["min"])
        holgura = (1 - pos) if c["sentido"] > 0 else pos      # más margen para moverse = mejor candidato
        candidatos.append((-holgura, orden, c, v, round(nuevo, 1)))
    candidatos.sort(key=lambda t: (t[0], t[1]))
    for i, (_, _, c, v, nuevo) in enumerate(candidatos):
        recs.append({"tipo": "ajuste", "principal": i == 0, "regla_id": c["regla"], "parametro": c["param"],
                     "valor_actual": v, "valor_propuesto": nuevo, "justificacion": c["por_que"],
                     "confianza": "media" if i == 0 else "baja", "solo_lectura": True,
                     "requiere_confirmacion_tecnico": True})
    if not candidatos:
        recs.append({"tipo": "revision", "regla_id": "R-ESC", "justificacion":
                     "Ningún ajuste seguro disponible: escalar a un técnico experto.",
                     "confianza": "baja", "solo_lectura": True})
    return recs
