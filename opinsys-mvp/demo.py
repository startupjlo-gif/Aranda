"""Demo local sin Docker: broker embebido + backend + pasarela + cámara simulada.
Uso: python demo.py"""
import time

from opinsys import camera_adapter, events
from opinsys.backend import Ingesta
from opinsys.broker_dev import BrokerDev
from opinsys.gateway import Gateway
from opinsys.store import Store

C, P, M, PORT = "demo", "planta1", "iny-01", 18840
broker = BrokerDev(PORT).start()
store = Store()
ing = Ingesta(store, "127.0.0.1", PORT); ing.iniciar()
gw = Gateway(C, P, M, "127.0.0.1", PORT); gw.iniciar()

gw.publicar(events.nuevo_evento("contexto", C, P, M, {"molde_id": "molde-A", "material": "PP", "temp_objetivo_molde_c": 60}))
for esc in ("frio_general", "zona_fria", "uniforme"):
    cam = camera_adapter.CamaraSimulada(esc, 60, seed=7)
    gw.publicar(camera_adapter.a_evento(cam, cam.leer(), "molde-A", C, P, M))
    time.sleep(1.0)

print("\n=== Ciclos abiertos por la cámara térmica ===")
for c in reversed(store.ciclos()):
    d = store.ciclo(c["ciclo_id"])
    a = d["analisis"]
    print(f"{c['ciclo_id']}  veredicto={a['veredicto'].upper():8}  estado={c['estado']}")
    print(f"   media {a['media_c']} °C | ΔT zonas {a['delta_t_zonas_c']} °C | objetivo {a['objetivo_c']} °C")
    for m in a["motivos"][:3]:
        print(f"   - {m}")
gw.detener(); ing.detener(); broker.stop()
