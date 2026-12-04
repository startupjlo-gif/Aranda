"""Servidor de la demo: UI web del técnico + API + simulación completa en un solo proceso.
Uso: python -m opinsys.ui_app   (http://localhost:8000). Si MQTT_HOST no está definido, usa un broker embebido."""
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .backend import Ingesta, crear_app
from .broker_dev import BrokerDev
from .gateway import Gateway
from .sim_control import ErrorFlujo, Simulacion
from .store import Store

UI = Path(__file__).parent.parent / "web" / "index.html"


class Escenario(BaseModel):
    escenario: str


class Disparo(BaseModel):
    forzar: bool = False


class Evaluacion(BaseModel):
    modo: str = "manual"          # manual | auto (inspección simulada)
    resultado: str = "ok"
    tipo_defecto: str | None = None
    severidad: str = "media"
    notas: str = ""


class Ajuste(BaseModel):
    parametro: str
    valor: float
    desde_recomendacion: bool = False


def crear_app_ui(mqtt_host=None, mqtt_port=1883, puerto_opcua=4860):
    mqtt_host = mqtt_host or os.environ.get("MQTT_HOST")
    ctx = {}
    store = Store(os.environ.get("DB_PATH", ":memory:"))

    @asynccontextmanager
    async def lifespan(app):
        broker = None
        host, port = mqtt_host, mqtt_port
        if not host:
            port = int(os.environ.get("BROKER_DEV_PORT", 18850))
            broker = BrokerDev(port).start()
            host = "127.0.0.1"
        ing = Ingesta(store, host, port); ing.iniciar()
        gw = Gateway("demo", "planta1", "iny-01", host, port); gw.iniciar()
        sim = Simulacion(store, ing, gw, puerto_opcua=puerto_opcua)
        await sim.iniciar()
        ctx.update(sim=sim, store=store)
        app.state.store, app.state.sim = store, sim
        yield
        await sim.detener(); gw.detener(); ing.detener()
        if broker:
            broker.stop()

    app = crear_app(store, iniciar_ingesta=False)   # la ingesta la arranca el lifespan de la UI
    app.router.lifespan_context = lifespan

    def llamar(coro_fn):
        async def _run(*a, **k):
            try:
                return await coro_fn(*a, **k)
            except ErrorFlujo as e:
                raise HTTPException(409, str(e))
        return _run

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(UI)

    @app.get("/sim/estado")
    async def estado():
        return await ctx["sim"].estado()

    @app.post("/sim/escenario")
    async def escenario(b: Escenario):
        await llamar(ctx["sim"].set_escenario)(b.escenario)
        return await ctx["sim"].estado()

    @app.post("/sim/termografia")
    async def termografia():
        await llamar(ctx["sim"].capturar)()
        return await ctx["sim"].estado()

    @app.post("/sim/disparar")
    async def disparar(b: Disparo):
        await llamar(ctx["sim"].disparar)(b.forzar)
        return await ctx["sim"].estado()

    @app.post("/sim/evaluar")
    async def evaluar(b: Evaluacion):
        await llamar(ctx["sim"].evaluar)(b.modo, b.resultado, b.tipo_defecto, b.severidad, b.notas)
        return await ctx["sim"].estado()

    @app.post("/sim/aplicar")
    async def aplicar(b: Ajuste):
        await llamar(ctx["sim"].aplicar)(b.parametro, b.valor, b.desde_recomendacion)
        return await ctx["sim"].estado()

    @app.post("/sim/reiniciar")
    async def reiniciar():
        await ctx["sim"].reiniciar()
        return await ctx["sim"].estado()

    return app


app = crear_app_ui()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("opinsys.ui_app:app", host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8000)))
