"""Adaptador OPC UA de la pasarela: SOLO LEE. Se suscribe al fin de ciclo (CycleCounter) y a los
parámetros, y publica eventos `ciclo` y `cambio_parametro` por el gateway. Nunca escribe en la máquina."""
import asyncio

from asyncua import Client

from . import events


class AdaptadorOpcUa:
    def __init__(self, gateway, url, cliente, planta, maquina):
        self.gw, self.url = gateway, url
        self.cliente, self.planta, self.maquina = cliente, planta, maquina
        self.client = Client(url)
        self.params = {}          # nombre -> último valor
        self.nodo_nombre = {}
        self.n_dur = None
        self.pub = []             # eventos publicados (útil en tests/depuración)
        self.origen = {}          # parametro -> origen del próximo cambio (lo marca la UI del técnico)

    async def conectar(self):
        await self.client.connect()
        idx = await self.client.get_namespace_index("urn:opinsys:inyectora-simulada")
        raiz = await self.client.nodes.objects.get_child([f"{idx}:Inyectora"])
        par = await raiz.get_child([f"{idx}:Parametros"])
        est = await raiz.get_child([f"{idx}:Estado"])
        self.n_dur = await est.get_child([f"{idx}:CycleDuration_s"])
        n_cnt = await est.get_child([f"{idx}:CycleCounter"])
        nodos = {}
        for n in await par.get_children():
            nombre = (await n.read_browse_name()).Name
            nodos[nombre] = n
            self.nodo_nombre[n.nodeid] = nombre
            self.params[nombre] = await n.read_value()
        self.n_cnt = n_cnt
        self._cnt_id = n_cnt.nodeid
        self._cnt_prev = None
        self.sub = await self.client.create_subscription(100, self)
        await self.sub.subscribe_data_change(list(nodos.values()))
        await self.sub.subscribe_data_change(n_cnt)

    async def desconectar(self):
        await self.client.disconnect()

    async def _publicar(self, ev):
        self.pub.append(ev)
        await asyncio.get_running_loop().run_in_executor(None, self.gw.publicar, ev)

    # callback de asyncua (suscripción)
    def datachange_notification(self, node, val, data):
        asyncio.get_running_loop().create_task(self._on_cambio(node, val))

    async def _on_cambio(self, node, val):
        if node.nodeid == self._cnt_id:
            prev, self._cnt_prev = self._cnt_prev, val
            if prev is None or val == prev:
                return
            dur = await self.n_dur.read_value()
            ev = events.nuevo_evento("ciclo", self.cliente, self.planta, self.maquina,
                                     {"numero": int(val), "duracion_s": float(dur), "parametros": dict(self.params)})
            await self._publicar(ev)
            return
        nombre = self.nodo_nombre.get(node.nodeid)
        if nombre is None:
            return
        anterior, self.params[nombre] = self.params[nombre], float(val)
        if float(anterior) != float(val):
            await self._publicar(events.nuevo_evento(
                "cambio_parametro", self.cliente, self.planta, self.maquina,
                {"parametro": nombre, "valor_anterior": float(anterior), "valor_nuevo": float(val), "origen": self.origen.pop(nombre, "tecnico")}))
