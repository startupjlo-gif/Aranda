import time

import pytest

from opinsys import analysis, camera_adapter, events, thermal_sim
from opinsys.backend import Ingesta
from opinsys.broker_dev import BrokerDev
from opinsys.gateway import Gateway
from opinsys.store import Store

C, P, M = "demo", "planta1", "iny-01"


def espera(cond, t=8):
    fin = time.time() + t
    while time.time() < fin:
        if cond():
            return True
        time.sleep(0.1)
    return False


def evento_termo(escenario, seed=1):
    cam = camera_adapter.CamaraSimulada(escenario, seed=seed)
    return camera_adapter.a_evento(cam, cam.leer(), "molde-A", C, P, M)


# --- contrato de datos ---
def test_schema_acepta_termografia():
    events.validar(evento_termo("uniforme"))


def test_schema_rechaza_payload_malo():
    ev = evento_termo("uniforme")
    del ev["payload"]["frame"]
    with pytest.raises(events.EventoInvalido):
        events.validar(ev)


def test_schema_todos_los_tipos():
    cargas = {
        "ciclo": {"numero": 1, "duracion_s": 30, "parametros": {"t_fusion_c": 230}},
        "cambio_parametro": {"parametro": "p_mantenimiento_bar", "valor_anterior": 400, "valor_nuevo": 450, "origen": "tecnico"},
        "alarma": {"codigo": "A12", "severidad": "aviso", "mensaje": "x"},
        "contexto": {"molde_id": "molde-A", "material": "PP", "temp_objetivo_molde_c": 60},
        "defecto": {"resultado": "defecto", "tipo_defecto": "deformacion"},
    }
    for tipo, p in cargas.items():
        events.nuevo_evento(tipo, C, P, M, p)


# --- análisis ---
@pytest.mark.parametrize("esc,esperado", [("uniforme", "apto"), ("zona_fria", "no_apto"),
                                          ("gradiente", "no_apto"), ("punto_caliente", "no_apto"),
                                          ("frio_general", "no_apto")])
def test_veredicto_por_escenario(esc, esperado):
    assert analysis.analizar(thermal_sim.generar_frame(esc, seed=1), 60)["veredicto"] == esperado


def test_zona_fria_localizada_a_la_izquierda():
    a = analysis.analizar(thermal_sim.generar_frame("zona_fria", seed=1), 60)
    assert any(z["estado"] == "fria" and "izquierda" in z["nombre"] for z in a["zonas"])


def test_comparar_con_referencia():
    ref = thermal_sim.generar_frame("uniforme", seed=1)
    assert analysis.comparar_con_referencia(ref, ref)["rmse_c"] == 0
    assert analysis.comparar_con_referencia(thermal_sim.generar_frame("zona_fria", seed=1), ref)["max_abs_c"] > 10


# --- punta a punta con broker real ---
@pytest.fixture
def entorno():
    broker = BrokerDev(18831).start()
    store = Store()
    ing = Ingesta(store, "127.0.0.1", 18831)
    assert ing.iniciar()
    gw = Gateway(C, P, M, "127.0.0.1", 18831)
    assert gw.iniciar()
    yield broker, store, ing, gw
    gw.detener(); ing.detener(); broker.stop()


def test_termografia_abre_ciclo(entorno):
    _, store, ing, gw = entorno
    assert gw.publicar(events.nuevo_evento("contexto", C, P, M, {"molde_id": "molde-A", "material": "PP", "temp_objetivo_molde_c": 60}))
    assert gw.publicar(evento_termo("zona_fria"))
    assert espera(lambda: len(store.ciclos()) == 1)
    c = store.ciclos()[0]
    assert c["veredicto"] == "no_apto" and c["estado"] == "bloqueado_termico"
    # un evento posterior se vincula al ciclo abierto
    gw.publicar(events.nuevo_evento("defecto", C, P, M, {"resultado": "ok"}))
    assert espera(lambda: len(store.ciclo(c["ciclo_id"])["eventos"]) == 2)  # termografía + defecto (el contexto previo no pertenece al ciclo)


def test_cola_offline_reenvia(entorno):
    _, store, ing, gw = entorno
    gw.c._sock.close()     # corte abrupto de red
    assert espera(lambda: not gw.conectado.is_set()), 'la pasarela no detectó la caída'
    assert not gw.publicar(evento_termo("uniforme"))      # queda en cola local
    assert gw.pendientes() == 1 and len(store.ciclos()) == 0
    assert espera(lambda: gw.conectado.is_set(), 20), 'no reconectó'
    assert espera(lambda: gw.pendientes() == 0, 20), f'cola sin vaciar: {gw.pendientes()}'   # paho reconecta solo
    assert espera(lambda: len(store.ciclos()) == 1), 'el backend no recibió el ciclo tras reconectar'
    assert store.ciclos()[0]["estado"] == "listo_para_disparo"


def test_duplicado_qos1_no_duplica_ciclo(entorno):
    _, store, ing, gw = entorno
    ev = evento_termo("uniforme")
    ing.procesar(ev); ing.procesar(dict(ev))
    assert len(store.ciclos()) == 1


def test_last_will_pasarela_caida(entorno):
    _, store, ing, gw = entorno
    assert espera(lambda: any(p["estado"] == "online" for p in store.pasarelas()))
    gw.c._sock.close()   # corte abrupto -> el broker publica el Last Will
    assert espera(lambda: any(p["estado"] == "offline" for p in store.pasarelas()), 20)
