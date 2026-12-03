"""Inyectora virtual con servidor OPC UA (subconjunto estilo EUROMAP 77).
Árbol: Objects/Inyectora/{Parametros/*, Estado/{CycleCounter, CycleDuration_s, Disparar()}}.
Los parámetros son escribibles por el cliente OPC UA: representan al técnico ajustando en el HMI.
La IA (gateway) solo LEE. `Simulacion/ResultadoReal` existe solo para el técnico simulado."""
import asyncio
import json

from asyncua import Server, ua

from . import proceso_modelo

NS_URI = "urn:opinsys:inyectora-simulada"


class InyectoraVirtual:
    def __init__(self, puerto=4840, modelo=None):
        self.puerto = puerto
        self.modelo = modelo or proceso_modelo.cargar()
        self.termico = None                 # último análisis térmico del molde (lo fija el escenario)
        self.server = Server()
        self.nodos = {}
        self.contador = 0

    async def iniciar(self):
        s = self.server
        await s.init()
        s.set_endpoint(f"opc.tcp://127.0.0.1:{self.puerto}/opinsys")
        s.set_server_name("Inyectora virtual Opinsys")
        idx = await s.register_namespace(NS_URI)
        self.idx = idx
        raiz = await s.nodes.objects.add_object(idx, "Inyectora")
        par = await raiz.add_object(idx, "Parametros")
        for k, v in self.modelo["parametros_iniciales"].items():
            n = await par.add_variable(idx, k, float(v))
            await n.set_writable()
            self.nodos[k] = n
        est = await raiz.add_object(idx, "Estado")
        self.n_cnt = await est.add_variable(idx, "CycleCounter", 0)
        self.n_dur = await est.add_variable(idx, "CycleDuration_s", 0.0)
        sim = await raiz.add_object(idx, "Simulacion")
        self.n_real = await sim.add_variable(idx, "ResultadoReal", "{}")
        await est.add_method(idx, "Disparar", self._disparar)
        await s.start()
        return self

    async def detener(self):
        await self.server.stop()

    async def parametros(self):
        return {k: await n.read_value() for k, n in self.nodos.items()}

    async def _disparar(self, parent):
        await self.ciclo()
        return []

    async def ciclo(self):
        p = await self.parametros()
        dur = p["t_mantenimiento_s"] + p["t_enfriamiento_s"] + 4.0
        res = proceso_modelo.evaluar(p, self.termico, self.modelo)
        await self.n_real.write_value(json.dumps(res))
        await self.n_dur.write_value(float(dur))
        self.contador += 1
        await self.n_cnt.write_value(self.contador)     # el cambio del contador = fin de ciclo
        return res
