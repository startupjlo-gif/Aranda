import asyncio

import pytest
from fastapi.testclient import TestClient

from opinsys import analysis, proceso_modelo, reglas, thermal_sim
from opinsys.backend import Ingesta, crear_app
from opinsys.broker_dev import BrokerDev
from opinsys.escenario import ejecutar, esperar
from opinsys.gateway import Gateway
from opinsys.machine_sim import InyectoraVirtual
from opinsys.opcua_adapter import AdaptadorOpcUa
from opinsys.store import Store

C, P, M = "demo", "planta1", "iny-01"
BASE = proceso_modelo.cargar()["parametros_iniciales"]
CFG = reglas.cargar()


# --- modelo de proceso (máquina virtual) ---
def test_parametros_iniciales_dan_pieza_ok():
    assert proceso_modelo.evaluar(BASE)["resultado"] == "ok"


@pytest.mark.parametrize("param,valor,defecto", [
    ("p_mantenimiento_bar", 340, "chupados"), ("p_mantenimiento_bar", 560, "rebabas"),
    ("t_fusion_c", 205, "pieza_incompleta"), ("t_fusion_c", 260, "quemaduras"),
    ("t_enfriamiento_s", 9, "deformacion")])
def test_defectos_por_parametro(param, valor, defecto):
    r = proceso_modelo.evaluar({**BASE, param: valor})
    assert r["resultado"] == "defecto" and r["tipo_defecto"] == defecto


def test_termica_provoca_defecto():
    a = analysis.analizar(thermal_sim.generar_frame("zona_fria", seed=1), 60)
    assert proceso_modelo.evaluar(BASE, a)["tipo_defecto"] in ("deformacion", "lineas_de_union")
    a = analysis.analizar(thermal_sim.generar_frame("frio_general", seed=1), 60)
    assert proceso_modelo.evaluar(BASE, a)["tipo_defecto"] == "pieza_incompleta"


# --- reglas ---
def test_recomendacion_respeta_paso_y_margenes():
    for defecto in CFG["defectos"]:
        for r in reglas.recomendar_ajuste(defecto, BASE, None, CFG):
            if r["tipo"] == "ajuste":
                m = CFG["margenes_seguros"][r["parametro"]]
                assert m["min"] <= r["valor_propuesto"] <= m["max"]
                assert abs(r["valor_propuesto"] - r["valor_actual"]) <= r["valor_actual"] * m["paso_max_pct"] / 100 + 0.1
                assert r["solo_lectura"] and r["requiere_confirmacion_tecnico"]


def test_un_solo_principal_y_elige_parametro_con_mas_holgura():
    recs = reglas.recomendar_ajuste("pieza_incompleta", {**BASE, "t_fusion_c": 205}, None, CFG)
    assert [r["principal"] for r in recs] == [True, False]
    assert recs[0]["parametro"] == "t_fusion_c"          # el más alejado de su límite superior de margen


def test_en_el_limite_seguro_escala_a_experto():
    p = {**BASE, "t_enfriamiento_s": 40}
    assert reglas.recomendar_ajuste("deformacion", p, None, CFG)[0]["regla_id"] == "R-ESC"


def test_defecto_con_causa_termica_recomienda_termica_primero():
    a = analysis.analizar(thermal_sim.generar_frame("zona_fria", seed=1), 60)
    recs = reglas.recomendar_ajuste("deformacion", BASE, a, CFG)
    assert recs[0]["tipo"] == "revision" and "Causa probable térmica" in recs[0]["justificacion"]


# --- adaptador OPC UA (solo lectura) ---
class GWFalso:
    def __init__(self): self.ev = []
    def publicar(self, e): self.ev.append(e)


def test_adaptador_opcua_publica_ciclo_y_cambios():
    async def main():
        m = await InyectoraVirtual(4851).iniciar()
        gw = GWFalso()
        a = AdaptadorOpcUa(gw, "opc.tcp://127.0.0.1:4851/opinsys", C, P, M)
        await a.conectar()
        await m.nodos["p_mantenimiento_bar"].write_value(400.0)
        await m.ciclo()
        assert await esperar(lambda: {e["tipo"] for e in gw.ev} == {"cambio_parametro", "ciclo"}, 5)
        ciclo = next(e for e in gw.ev if e["tipo"] == "ciclo")
        assert ciclo["payload"]["parametros"]["p_mantenimiento_bar"] == 400.0
        assert not hasattr(a, "escribir")    # el adaptador no tiene ruta de escritura
        await a.desconectar(); await m.detener()
    asyncio.run(main())


# --- lazo cerrado completo ---
@pytest.fixture
def entorno():
    broker = BrokerDev(18832).start()
    store = Store()
    ing = Ingesta(store, "127.0.0.1", 18832); assert ing.iniciar()
    gw = Gateway(C, P, M, "127.0.0.1", 18832); assert gw.iniciar()
    yield store, gw, ing
    gw.detener(); ing.detener(); broker.stop()


@pytest.mark.parametrize("esc,param,valor,ciclos_min", [
    ("zona_fria", "p_mantenimiento_bar", 340, 4),      # térmica bloqueada + 2 ajustes
    ("uniforme", "p_mantenimiento_bar", 560, 2),       # rebabas
    ("uniforme", "t_fusion_c", 205, 2),                # pieza incompleta
    ("uniforme", "t_enfriamiento_s", 18, 1)  # ya correcto: receta al primer disparo
])
def test_lazo_cerrado_llega_a_receta_validada(entorno, esc, param, valor, ciclos_min):
    store, gw, ing = entorno
    async def main():
        maq = await InyectoraVirtual(4852).iniciar()
        try:
            return await ejecutar(maq, gw, store, C, P, M, escenario_termico=esc,
                                  parametros_iniciales={param: valor}, log=lambda *_: None)
        finally:
            await maq.detener()
    h = asyncio.run(main())
    assert h[-1]["estado"] == "receta_validada" and len(h) >= ciclos_min
    assert store.receta("molde-A")["parametros"]
    if esc == "zona_fria":
        assert h[0]["estado"] == "bloqueado_termico" and h[1]["veredicto_termico"] == "apto"
    # el asistente nunca escribió en la máquina: todos los cambios son origen técnico
    cambios = [e for e in ing.store.db.execute("SELECT json FROM eventos WHERE tipo='cambio_parametro'")]
    assert all('"origen": "tecnico"' in c["json"] for c in cambios)


def test_api_recomendaciones_y_receta_y_comparacion(entorno):
    store, gw, ing = entorno
    async def main():
        maq = await InyectoraVirtual(4853).iniciar()
        try:
            await ejecutar(maq, gw, store, C, P, M, escenario_termico="uniforme",
                           parametros_iniciales={"p_mantenimiento_bar": 340}, log=lambda *_: None)
        finally:
            await maq.detener()
    asyncio.run(main())
    cli = TestClient(crear_app(store, ing))
    assert cli.get("/recetas/molde-A").json()["parametros"]["p_mantenimiento_bar"] > 380
    assert cli.get("/recetas/otro").status_code == 404
    con_recs = next(c for c in cli.get("/ciclos").json() if cli.get(f"/ciclos/{c['ciclo_id']}/recomendaciones").json())
    assert cli.get(f"/ciclos/{con_recs['ciclo_id']}/recomendaciones").json()[0]["recomendaciones"][0]["tipo"] == "ajuste"
    # con receta guardada, la siguiente termografía se compara contra la huella buena
    from opinsys import camera_adapter
    cam = camera_adapter.CamaraSimulada("zona_fria", seed=3)
    ing.procesar(camera_adapter.a_evento(cam, cam.leer(), "molde-A", C, P, M))
    nuevo = cli.get("/ciclos").json()[0]["ciclo_id"]
    assert cli.get(f"/ciclos/{nuevo}").json()["analisis"]["comparacion_receta"]["max_abs_c"] > 10
