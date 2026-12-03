"""Cámara térmica simulada: genera termogramas del molde abierto por escenario."""
import numpy as np

ESCENARIOS = ("uniforme", "zona_fria", "gradiente", "punto_caliente", "frio_general")


def generar_frame(escenario="uniforme", filas=24, columnas=32, objetivo=60.0, ruido=0.4, seed=None):
    """Devuelve matriz (filas x columnas) en °C."""
    if escenario not in ESCENARIOS:
        raise ValueError(f"escenario desconocido: {escenario}. Opciones: {ESCENARIOS}")
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:filas, 0:columnas]
    frame = np.full((filas, columnas), float(objetivo))
    # perfil suave natural: bordes ligeramente más fríos (pérdida al ambiente)
    cy, cx = (filas - 1) / 2, (columnas - 1) / 2
    r = np.sqrt(((y - cy) / filas) ** 2 + ((x - cx) / columnas) ** 2)
    frame -= 1.2 * r

    if escenario == "zona_fria":      # canal de atemperado obstruido, lado izquierdo
        d = np.sqrt((y - filas * 0.35) ** 2 + (x - columnas * 0.2) ** 2)
        frame -= 22.0 * np.exp(-(d / (columnas * 0.18)) ** 2)
    elif escenario == "gradiente":    # caudal desigual entre lados
        frame += np.linspace(-6.0, 6.0, columnas)[None, :]
    elif escenario == "punto_caliente":
        d = np.sqrt((y - filas * 0.6) ** 2 + (x - columnas * 0.7) ** 2)
        frame += 20.0 * np.exp(-(d / (columnas * 0.16)) ** 2)
    elif escenario == "frio_general":  # molde sin alcanzar temperatura
        frame -= 18.0

    frame += rng.normal(0, ruido, frame.shape)
    return np.round(frame, 1)
