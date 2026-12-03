"""Adaptador de cámara térmica -> modelo común. Añadir otra cámara = otro adaptador + YAML."""
import yaml
from pathlib import Path

from . import events, thermal_sim

CONFIG = Path(__file__).parent.parent / "config" / "camera_adapter.yaml"


def a_celsius(v, unidad):
    return {"C": lambda x: x, "K": lambda x: x - 273.15, "F": lambda x: (x - 32) * 5 / 9}[unidad](v)


class CamaraSimulada:
    """Fuente de frames simulada; una cámara real implementaría la misma interfaz leer()."""

    def __init__(self, escenario="uniforme", objetivo=60.0, config=CONFIG, seed=None):
        self.cfg = yaml.safe_load(Path(config).read_text())
        self.escenario, self.objetivo, self.seed = escenario, objetivo, seed

    def leer(self):
        return thermal_sim.generar_frame(self.escenario, self.cfg["filas"], self.cfg["columnas"],
                                         self.objetivo, seed=self.seed).tolist()


def a_evento(camara, frame, molde_id, cliente, planta, maquina, camera_id="cam-01"):
    cfg = camara.cfg
    frame = [[round(a_celsius(v, cfg["unidad_origen"]), 1) for v in fila] for fila in frame]
    return events.nuevo_evento("termografia", cliente, planta, maquina, {
        "camera_id": camera_id, "modo": cfg["modo"], "molde_id": molde_id, "unidad": "C",
        "filas": len(frame), "columnas": len(frame[0]), "frame": frame})
