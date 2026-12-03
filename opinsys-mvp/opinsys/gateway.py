"""Pasarela edge: envuelve lecturas en eventos, valida y publica por MQTT.
Cola local en SQLite: si no hay conexión, reenvía cuando vuelve. Solo conexión saliente."""
import json
import sqlite3
import threading
import time

import paho.mqtt.client as mqtt

from . import events


class Gateway:
    def __init__(self, cliente, planta, maquina, host="localhost", port=1883,
                 cola_path=":memory:", tls=None, gateway_id=None):
        self.cliente, self.planta, self.maquina = cliente, planta, maquina
        self.host, self.port = host, port
        self.conectado = threading.Event()
        self.lock = threading.Lock()
        self.cola = sqlite3.connect(cola_path, check_same_thread=False)
        self.cola.execute("CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, tema TEXT, body TEXT)")
        self.tema_estado = events.tema(cliente, planta, maquina, "estado")
        cid = gateway_id or f"gw-{cliente}-{planta}-{maquina}"
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid)
        if tls:  # mTLS: un certificado por pasarela (puerto 8883)
            self.c.tls_set(ca_certs=tls["ca"], certfile=tls["cert"], keyfile=tls["key"])
        self.c.will_set(self.tema_estado, "offline", qos=1, retain=True)  # Last Will
        self.c.on_connect = self._on_connect
        self.c.on_disconnect = self._on_disconnect

    def _on_connect(self, c, ud, flags, rc, props=None):
        if rc == 0:
            c.publish(self.tema_estado, "online", qos=1, retain=True)
            self.conectado.set()
            # en hilo aparte: esperar ACKs dentro del callback bloquearía el hilo de red
            threading.Thread(target=self.vaciar_cola, daemon=True).start()

    def _on_disconnect(self, c, ud, flags, rc, props=None):
        self.conectado.clear()

    def iniciar(self, esperar=5.0):
        self.c.connect_async(self.host, self.port, keepalive=15)
        self.c.loop_start()
        return self.conectado.wait(esperar)

    def detener(self):
        try:
            self.c.publish(self.tema_estado, "offline", qos=1, retain=True).wait_for_publish(2)
        except Exception:
            pass
        self.c.loop_stop()
        self.c.disconnect()

    def encolar(self, evento):
        events.validar(evento)
        tema = events.tema(evento["cliente"], evento["planta"], evento["maquina"], evento["tipo"])
        with self.lock:
            self.cola.execute("INSERT INTO outbox(tema, body) VALUES(?,?)", (tema, json.dumps(evento)))
            self.cola.commit()

    def pendientes(self):
        with self.lock:
            return self.cola.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def vaciar_cola(self):
        with self.lock:
            filas = self.cola.execute("SELECT id, tema, body FROM outbox ORDER BY id").fetchall()
            for id_, tema, body in filas:
                if not self.conectado.is_set():
                    return
                info = self.c.publish(tema, body, qos=1)   # QoS 1 para ciclos
                info.wait_for_publish(5)
                if not info.is_published():
                    return
                self.cola.execute("DELETE FROM outbox WHERE id=?", (id_,))
                self.cola.commit()

    def publicar(self, evento):
        """Encola y envía; si no hay conexión queda en disco hasta que vuelva."""
        self.encolar(evento)
        if self.conectado.is_set():
            self.vaciar_cola()
        return self.pendientes() == 0
