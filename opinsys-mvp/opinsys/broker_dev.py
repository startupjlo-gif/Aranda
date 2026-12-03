"""Broker MQTT embebido para desarrollo/tests sin Docker (en producción: Mosquitto/EMQX)."""
import asyncio
import threading

from amqtt.broker import Broker


def config(port):
    return {"listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{port}"}},
            "sys_interval": 0, "auth": {"allow-anonymous": True, "plugins": ["auth_anonymous"]},
            "topic-check": {"enabled": False}}


class BrokerDev:
    def __init__(self, port=18830):
        self.port = port
        self.loop = asyncio.new_event_loop()
        self.broker = None
        self.listo = threading.Event()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        async def arrancar():
            self.broker = Broker(config(self.port))
            await self.broker.start()
        self.loop.run_until_complete(arrancar())
        self.listo.set()
        self.loop.run_forever()

    def start(self):
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()
        self.listo.wait(10)
        return self

    def stop(self):
        fut = asyncio.run_coroutine_threadsafe(self.broker.shutdown(), self.loop)
        fut.result(10)
        self.loop.call_soon_threadsafe(self.loop.stop)
