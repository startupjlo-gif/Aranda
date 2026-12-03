import os

import pytest
from fastapi.testclient import TestClient

from opinsys.ui_app import crear_app_ui


@pytest.fixture
def cli():
    os.environ["BROKER_DEV_PORT"] = "18851"
    with TestClient(crear_app_ui(puerto_opcua=4861)) as c:
        yield c


def post(c, ruta, **body):
    return c.post(ruta, json=body)


def test_index_se_sirve(cli):
    r = cli.get("/")
    assert r.status_code == 200 and "Opinsys" in r.text


def test_flujo_bloqueo_forzado_y_receta(cli):
    # sin termografía no se puede disparar
    assert post(cli, "/sim/disparar").status_code == 409
    post(cli, "/sim/aplicar", parametro="p_mantenimiento_bar", valor=340)
    post(cli, "/sim/escenario", escenario="zona_fria")
    e = post(cli, "/sim/termografia").json()
    assert e["ciclo"]["estado"] == "bloqueado_termico"
    assert e["ciclo"]["recomendaciones"][0]["recomendaciones"][0]["regla_id"] == "T-zona_fria"
    # bloqueado: 409 salvo forzar; forzar deja una alarma registrada
    assert post(cli, "/sim/disparar", forzar=False).status_code == 409
    e = post(cli, "/sim/disparar", forzar=True).json()
    assert e["disparo_forzado"] and e["ciclo"]["estado"] == "disparado"
    e = post(cli, "/sim/evaluar", modo="auto").json()
    assert e["ciclo"]["estado"] == "ajuste_propuesto" and e["defecto"]["resultado"] == "defecto"
    # con causa térmica probable, la primera recomendación es térmica y no tocar parámetros
    primera = e["ciclo"]["recomendaciones"][-1]["recomendaciones"][0]
    assert primera["tipo"] == "revision" and "Causa probable térmica" in primera["justificacion"]


def test_cambiar_molde_exige_recapturar(cli):
    post(cli, "/sim/termografia")
    e = post(cli, "/sim/escenario", escenario="gradiente").json()
    assert e["termografia_desactualizada"]
    assert post(cli, "/sim/disparar").status_code == 409
    assert not post(cli, "/sim/termografia").json()["termografia_desactualizada"]


def test_aplicar_recomendacion_hasta_receta(cli):
    post(cli, "/sim/aplicar", parametro="p_mantenimiento_bar", valor=340)
    for _ in range(5):
        post(cli, "/sim/termografia"); post(cli, "/sim/disparar")
        e = post(cli, "/sim/evaluar", modo="auto").json()
        if e["ciclo"]["estado"] == "receta_validada":
            break
        rec = next(r for r in e["ciclo"]["recomendaciones"][-1]["recomendaciones"] if r.get("principal"))
        post(cli, "/sim/aplicar", parametro=rec["parametro"], valor=rec["valor_propuesto"], desde_recomendacion=True)
    assert e["ciclo"]["estado"] == "receta_validada" and e["receta"]["parametros"]["p_mantenimiento_bar"] > 380
    # trazabilidad: el cambio venía de una recomendación aceptada
    origenes = [r["json"] for r in cli.app.state.store.db.execute("SELECT json FROM eventos WHERE tipo='cambio_parametro'")]
    assert any("recomendacion_aceptada" in o for o in origenes)
    # no se puede evaluar dos veces el mismo ciclo
    assert post(cli, "/sim/evaluar", modo="auto").status_code == 409
    # reiniciar limpia historial y receta
    e = post(cli, "/sim/reiniciar").json()
    assert e["ciclo"] is None and e["receta"] is None and e["parametros"]["p_mantenimiento_bar"] == 450
