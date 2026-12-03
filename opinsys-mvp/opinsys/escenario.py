"""Lazo cerrado de demo: cámara -> pasarela -> bus -> backend -> reglas -> técnico simulado -> máquina.
El técnico simulado aplica la recomendación principal (la IA nunca escribe en la máquina)."""
import asyncio
import json

from . import camera_adapter, events
from .opcua_adapter import AdaptadorOpcUa


async def esperar(cond, t=15.0, paso=0.1):
    fin = asyncio.get_running_loop().time() + t
    while asyncio.get_running_loop().time() < fin:
        if cond():
            return True
        await asyncio.sleep(paso)
    return False


async def ejecutar(maquina, gw, store, cliente, planta, nombre_maq, molde_id="molde-A", escenario_termico="uniforme",
                   parametros_iniciales=None, objetivo=60.0, max_ciclos=8, log=print):
    """Devuelve la lista de ciclos recorridos [{ciclo_id, veredicto, estado, ...}] hasta receta validada."""
    adaptador = AdaptadorOpcUa(gw, f"opc.tcp://127.0.0.1:{maquina.puerto}/opinsys", cliente, planta, nombre_maq)
    await adaptador.conectar()
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, gw.publicar, events.nuevo_evento(
        "contexto", cliente, planta, nombre_maq, {"molde_id": molde_id, "material": "PP", "temp_objetivo_molde_c": objetivo}))
    for k, v in (parametros_iniciales or {}).items():
        await maquina.nodos[k].write_value(float(v))
    await asyncio.sleep(0.5)
    historial, esc = [], escenario_termico
    try:
        for n in range(1, max_ciclos + 1):
            # 1) la cámara térmica inicia el ciclo
            cam = camera_adapter.CamaraSimulada(esc, objetivo, seed=n)
            previos = len(store.ciclos())
            await loop.run_in_executor(None, gw.publicar, camera_adapter.a_evento(
                cam, cam.leer(), molde_id, cliente, planta, nombre_maq))
            assert await esperar(lambda: len(store.ciclos()) > previos), "el backend no abrió el ciclo"
            c = store.ciclos()[0]
            cid, d = c["ciclo_id"], store.ciclo(c["ciclo_id"])
            maquina.termico = d["analisis"]            # estado térmico real del molde para la máquina virtual
            paso = {"n": n, "ciclo_id": cid, "veredicto_termico": c["veredicto"], "escenario_termico": esc}
            log(f"[{n}] termografía {esc}: {c['veredicto'].upper()}")
            if c["estado"] == "bloqueado_termico":
                rec = store.recomendaciones(cid)[0]["recomendaciones"][0]
                log(f"    ⛔ disparo bloqueado. Recomendación: {rec['justificacion']}")
                esc = "uniforme"                        # el técnico corrige el atemperado
                paso.update(estado="bloqueado_termico", accion="corregir_termica")
                historial.append(paso)
                continue
            # 2) primer disparo
            params = await maquina.parametros()
            await maquina.ciclo()
            assert await esperar(lambda: store.ultimo_evento(cid, "ciclo") is not None), "no llegó el evento de ciclo"
            # 3) el técnico evalúa la pieza (inspección visual simulada)
            real = json.loads(await maquina.n_real.read_value())
            payload = {"resultado": real["resultado"]}
            if real["resultado"] == "defecto":
                payload.update(tipo_defecto=real["tipo_defecto"], severidad=real["severidad"])
            await loop.run_in_executor(None, gw.publicar, events.nuevo_evento("defecto", cliente, planta, nombre_maq, payload))
            assert await esperar(lambda: store.ciclo(cid)["estado"] in ("receta_validada", "ajuste_propuesto")), "sin reacción"
            estado = store.ciclo(cid)["estado"]
            paso.update(estado=estado, parametros=params, resultado=payload)
            if estado == "receta_validada":
                log(f"    ✅ pieza OK -> receta validada con huella térmica del molde")
                historial.append(paso)
                break
            # 4) recomendación -> el técnico decide y aplica
            rec = next(r for r in store.recomendaciones(cid)[-1]["recomendaciones"] if r.get("principal"))
            log(f"    ❌ {payload['tipo_defecto']} ({payload['severidad']}). Sugerencia {rec['regla_id']}: "
                f"{rec['parametro']} {rec['valor_actual']} -> {rec['valor_propuesto']}")
            await maquina.nodos[rec["parametro"]].write_value(float(rec["valor_propuesto"]))
            paso["accion"] = {"parametro": rec["parametro"], "valor": rec["valor_propuesto"]}
            historial.append(paso)
            await asyncio.sleep(0.3)
    finally:
        await adaptador.desconectar()
    return historial
