"""Proceso de la cámara+pasarela (contenedor `gateway`). Variables: MQTT_HOST, ESCENARIO, PERIODO_S, MOLDE_ID."""
import itertools
import os
import time

from . import camera_adapter, events
from .gateway import Gateway

C, P, M = os.environ.get("CLIENTE", "demo"), os.environ.get("PLANTA", "planta1"), os.environ.get("MAQUINA", "iny-01")


def main():
    gw = Gateway(C, P, M, os.environ.get("MQTT_HOST", "localhost"), int(os.environ.get("MQTT_PORT", 1883)),
                 cola_path=os.environ.get("COLA_PATH", "/data/cola.db"))
    gw.iniciar(30)
    objetivo = float(os.environ.get("TEMP_OBJETIVO", 60))
    molde = os.environ.get("MOLDE_ID", "molde-A")
    gw.publicar(events.nuevo_evento("contexto", C, P, M, {"molde_id": molde, "material": "PP", "temp_objetivo_molde_c": objetivo}))
    escenarios = os.environ.get("ESCENARIO", "zona_fria,uniforme").split(",")   # secuencia cíclica
    for esc in itertools.cycle(escenarios):
        cam = camera_adapter.CamaraSimulada(esc, objetivo)
        gw.publicar(camera_adapter.a_evento(cam, cam.leer(), molde, C, P, M))
        print(f"termografía enviada: {esc} (pendientes en cola: {gw.pendientes()})", flush=True)
        time.sleep(float(os.environ.get("PERIODO_S", 20)))


if __name__ == "__main__":
    main()
