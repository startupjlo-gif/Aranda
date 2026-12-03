"""Análisis del termograma: estadísticos, zonas y veredicto apto/dudoso/no_apto."""
import numpy as np

ZONAS_F, ZONAS_C = 3, 4
NOMBRES_F = ("superior", "central", "inferior")
NOMBRES_C = ("izquierda", "centro-izq", "centro-der", "derecha")

# Umbrales por defecto (configurables por molde/material más adelante)
UMBRALES = {
    "delta_t_apto": 5.0,       # °C máx. entre zonas para considerarlo uniforme
    "delta_t_dudoso": 8.0,
    "desv_objetivo_apto": 5.0,  # °C de desviación de la media respecto al objetivo
    "desv_objetivo_dudoso": 8.0,
    "desv_zona": 3.5,          # °C de una zona respecto a la media del molde
}


def analizar(frame, objetivo, umbrales=None):
    u = {**UMBRALES, **(umbrales or {})}
    a = np.asarray(frame, dtype=float)
    filas, cols = a.shape
    media = float(a.mean())

    zonas = []
    for i in range(ZONAS_F):
        for j in range(ZONAS_C):
            sub = a[i * filas // ZONAS_F:(i + 1) * filas // ZONAS_F,
                    j * cols // ZONAS_C:(j + 1) * cols // ZONAS_C]
            zm = float(sub.mean())
            dev = zm - media
            estado = "normal"
            if dev <= -u["desv_zona"]:
                estado = "fria"
            elif dev >= u["desv_zona"]:
                estado = "caliente"
            zonas.append({"nombre": f"{NOMBRES_F[i]}-{NOMBRES_C[j]}", "fila": i, "col": j,
                          "media_c": round(zm, 1), "desviacion_c": round(dev, 1), "estado": estado})

    zmeans = [z["media_c"] for z in zonas]
    delta_t = max(zmeans) - min(zmeans)
    desv_obj = media - objetivo

    if delta_t <= u["delta_t_apto"] and abs(desv_obj) <= u["desv_objetivo_apto"]:
        veredicto = "apto"
    elif delta_t <= u["delta_t_dudoso"] and abs(desv_obj) <= u["desv_objetivo_dudoso"]:
        veredicto = "dudoso"
    else:
        veredicto = "no_apto"

    motivos = []
    if abs(desv_obj) > u["desv_objetivo_apto"]:
        motivos.append(f"temperatura media {media:.1f} °C, {abs(desv_obj):.1f} °C "
                       f"{'por encima' if desv_obj > 0 else 'por debajo'} del objetivo ({objetivo:.1f} °C)")
    if delta_t > u["delta_t_apto"]:
        motivos.append(f"diferencia entre zonas de {delta_t:.1f} °C (límite {u['delta_t_apto']:.1f} °C)")
    for z in zonas:
        if z["estado"] != "normal":
            motivos.append(f"zona {z['nombre']} {z['estado']} ({z['desviacion_c']:+.1f} °C)")

    return {
        "media_c": round(media, 1), "min_c": round(float(a.min()), 1), "max_c": round(float(a.max()), 1),
        "desviacion_estandar_c": round(float(a.std()), 2),
        "delta_t_zonas_c": round(delta_t, 1), "desviacion_objetivo_c": round(desv_obj, 1),
        "objetivo_c": objetivo, "zonas": zonas, "veredicto": veredicto, "motivos": motivos,
    }


def comparar_con_referencia(frame, referencia):
    """Diferencia punto a punto contra la huella térmica buena del molde."""
    a, r = np.asarray(frame, float), np.asarray(referencia, float)
    if a.shape != r.shape:
        raise ValueError("resolución distinta a la referencia")
    d = a - r
    return {"rmse_c": round(float(np.sqrt((d ** 2).mean())), 2),
            "max_abs_c": round(float(np.abs(d).max()), 1)}
