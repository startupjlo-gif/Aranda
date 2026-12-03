"""Demo local sin Docker del ciclo completo (fases 1-5). Uso: python demo.py [escenario_termico] [p_mantenimiento]"""
import asyncio
import sys

from opinsys.backend import Ingesta
from opinsys.broker_dev import BrokerDev
from opinsys.escenario import ejecutar
from opinsys.gateway import Gateway
from opinsys.machine_sim import InyectoraVirtual
from opinsys.store import Store

C, P, M, PORT = "demo", "planta1", "iny-01", 18840


async def main(esc, p_mant):
    broker = BrokerDev(PORT).start()
    store = Store()
    ing = Ingesta(store, "127.0.0.1", PORT); ing.iniciar()
    gw = Gateway(C, P, M, "127.0.0.1", PORT); gw.iniciar()
    maq = await InyectoraVirtual(4842).iniciar()
    print(f"Molde con escenario térmico '{esc}', p_mantenimiento inicial {p_mant} bar\n")
    try:
        h = await ejecutar(maq, gw, store, C, P, M, escenario_termico=esc, parametros_iniciales={"p_mantenimiento_bar": p_mant})
        print(f"\nCiclos recorridos: {len(h)}. Receta final:", store.receta("molde-A")["parametros"] if store.receta("molde-A") else "sin receta")
    finally:
        await maq.detener(); gw.detener(); ing.detener(); broker.stop()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "zona_fria", float(sys.argv[2]) if len(sys.argv) > 2 else 340))
