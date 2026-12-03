"""Backend: se suscribe al bus, valida eventos, abre el ciclo al llegar una termografía."""
import json
import os
import threading

import paho.mqtt.client as mqtt
from fastapi import FastAPI, HTTPException

from . import analysis, events
from .store import Store


class Ingesta:
    def __init__(self, store, host="localhost", port=1883, objetivo_defecto=60.0):
        self.store, self.host, self.port = store, host, port
        self.objetivo_defecto = objetivo_defecto
        self.objetivos = {}        # (cliente, planta, maquina) -> temp objetivo, desde evento contexto
        self.rechazados = []
        self.conectado = threading.Event()
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="opinsys-backend")
        self.c.on_connect = self._on_connect
        self.c.on_message = self._on_message

    def _on_connect(self, c, ud, flags, rc, props=None):
        c.subscribe(events.TEMA_SUSCRIPCION, qos=1)
        self.conectado.set()

    def _on_message(self, c, ud, msg):
        partes = msg.topic.split("/")
        if partes[-1] == "estado":
            self.store.set_pasarela("/".join(partes[1:4]), msg.payload.decode(), "")
            return
        try:
            self.procesar(json.loads(msg.payload))
        except (events.EventoInvalido, ValueError) as e:
            self.rechazados.append({"tema": msg.topic, "error": str(e)})

    def procesar(self, ev):
        events.validar(ev)
        if self.store.evento_existe(ev["event_id"]):   # QoS 1 puede duplicar
            return
        clave = (ev["cliente"], ev["planta"], ev["maquina"])
        if ev["tipo"] == "contexto":
            self.objetivos[clave] = ev["payload"]["temp_objetivo_molde_c"]
        if ev["tipo"] == "termografia":
            objetivo = self.objetivos.get(clave, self.objetivo_defecto)
            a = analysis.analizar(ev["payload"]["frame"], objetivo)
            ev["ciclo_id"] = self.store.abrir_ciclo(ev, a)   # la termografía inicia el ciclo
        elif not ev.get("ciclo_id"):
            ev["ciclo_id"] = self.store.ciclo_abierto(*clave)
        self.store.guardar_evento(ev)

    def iniciar(self):
        self.c.connect_async(self.host, self.port, keepalive=30)
        self.c.loop_start()
        return self.conectado.wait(10)

    def detener(self):
        self.c.loop_stop()
        self.c.disconnect()


def crear_app(store=None, ingesta=None):
    store = store or Store(os.environ.get("DB_PATH", ":memory:"))
    app = FastAPI(title="Opinsys MVP")
    app.state.store = store

    @app.on_event("startup")
    def _start():
        if ingesta is None and os.environ.get("MQTT_HOST"):
            app.state.ingesta = Ingesta(store, os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", 1883)))
            app.state.ingesta.iniciar()

    @app.get("/health")
    def health():
        return {"ok": True, "pasarelas": store.pasarelas()}

    @app.get("/ciclos")
    def ciclos():
        return store.ciclos()

    @app.get("/ciclos/{ciclo_id}")
    def ciclo(ciclo_id: str, frame: bool = False):
        c = store.ciclo(ciclo_id, con_frame=frame)
        if not c:
            raise HTTPException(404, "ciclo no encontrado")
        return c

    return app


app = crear_app()
