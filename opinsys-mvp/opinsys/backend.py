"""Backend: se suscribe al bus, valida eventos, abre el ciclo al llegar una termografía."""
import json
import os
import threading

import paho.mqtt.client as mqtt
from fastapi import FastAPI, HTTPException

from . import analysis, events, reglas
from .store import Store


class Ingesta:
    def __init__(self, store, host="localhost", port=1883, objetivo_defecto=60.0):
        self.store, self.host, self.port = store, host, port
        self.objetivo_defecto = objetivo_defecto
        self.reglas = reglas.cargar()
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
        except Exception as e:   # un evento malo no debe matar el hilo de ingesta
            self.rechazados.append({"tema": msg.topic, "error": f"{type(e).__name__}: {e}"})

    def procesar(self, ev):
        events.validar(ev)
        if self.store.evento_existe(ev["event_id"]):   # QoS 1 puede duplicar
            return
        clave = (ev["cliente"], ev["planta"], ev["maquina"])
        if ev["tipo"] == "contexto":
            self.objetivos[clave] = ev["payload"]["temp_objetivo_molde_c"]
        if ev["tipo"] == "termografia":
            self._abrir_ciclo(ev, clave)
        else:
            if not ev.get("ciclo_id"):
                ev["ciclo_id"] = self.store.ciclo_abierto(*clave)
            self.store.guardar_evento(ev)
            self._reaccionar(ev)
            return
        self.store.guardar_evento(ev)

    def _abrir_ciclo(self, ev, clave):
        """La termografía inicia el ciclo: se analiza, se compara con la receta buena y se decide si hay luz verde."""
        objetivo = self.objetivos.get(clave, self.objetivo_defecto)
        a = analysis.analizar(ev["payload"]["frame"], objetivo)
        receta = self.store.receta(ev["payload"]["molde_id"], con_frame=True)
        if receta and len(receta["frame"]) == len(ev["payload"]["frame"]):
            a["comparacion_receta"] = analysis.comparar_con_referencia(ev["payload"]["frame"], receta["frame"])
        ev["ciclo_id"] = self.store.abrir_ciclo(ev, a)
        recs = reglas.recomendar_termica(a, self.reglas)
        if recs:
            self.store.guardar_recomendaciones(ev["ciclo_id"], "termografia_no_apta", recs)

    def _reaccionar(self, ev):
        """Reglas sobre eventos posteriores. Solo sugiere; nunca escribe en la máquina."""
        cid = ev.get("ciclo_id")
        if not cid:
            return
        if ev["tipo"] == "ciclo":
            self.store.set_estado(cid, "disparado")
        elif ev["tipo"] == "defecto":
            c = self.store.ciclo(cid, con_frame=True)
            ciclo_ev = self.store.ultimo_evento(cid, "ciclo")
            params = ciclo_ev["payload"]["parametros"] if ciclo_ev else {}
            if ev["payload"]["resultado"] == "ok":
                self.store.set_estado(cid, "receta_validada")
                self.store.guardar_receta(c["molde_id"], cid, params, c["frame"], ev["ts"])
            else:
                recs = reglas.recomendar_ajuste(ev["payload"].get("tipo_defecto", "otro"), params, c["analisis"], self.reglas)
                self.store.guardar_recomendaciones(cid, f"defecto:{ev['payload'].get('tipo_defecto')}", recs)
                self.store.set_estado(cid, "ajuste_propuesto")

    def iniciar(self):
        self.c.connect_async(self.host, self.port, keepalive=30)
        self.c.loop_start()
        return self.conectado.wait(10)

    def detener(self):
        self.c.loop_stop()
        self.c.disconnect()


def crear_app(store=None, ingesta=None, iniciar_ingesta=True):
    store = store or Store(os.environ.get("DB_PATH", ":memory:"))
    app = FastAPI(title="Opinsys MVP")
    app.state.store = store

    @app.on_event("startup")
    def _start():
        if iniciar_ingesta and ingesta is None and os.environ.get("MQTT_HOST"):
            app.state.ingesta = Ingesta(store, os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", 1883)))
            app.state.ingesta.iniciar()

    @app.get("/health")
    def health():
        return {"ok": True, "pasarelas": store.pasarelas()}

    @app.get("/ciclos")
    def ciclos():
        return store.ciclos()

    @app.get("/ciclos/{ciclo_id}/recomendaciones")
    def recomendaciones(ciclo_id: str):
        if not store.ciclo(ciclo_id):
            raise HTTPException(404, "ciclo no encontrado")
        return store.recomendaciones(ciclo_id)

    @app.get("/recetas/{molde_id}")
    def receta(molde_id: str, frame: bool = False):
        r = store.receta(molde_id, con_frame=frame)
        if not r:
            raise HTTPException(404, "sin receta validada para ese molde")
        return r

    @app.get("/ciclos/{ciclo_id}")
    def ciclo(ciclo_id: str, frame: bool = False):
        c = store.ciclo(ciclo_id, con_frame=frame)
        if not c:
            raise HTTPException(404, "ciclo no encontrado")
        return c

    return app


app = crear_app()
