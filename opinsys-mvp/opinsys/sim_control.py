"""Controlador de la simulación para la UI: máquina virtual + pasarela + cámara + técnico (manejado desde la web).
Todo el flujo real (OPC UA -> pasarela -> MQTT -> backend -> reglas) se usa tal cual; solo la máquina, la cámara
y las manos del técnico son simuladas."""
import asyncio
import json

from . import analysis, camera_adapter, events, thermal_sim
from .escenario import esperar
from .machine_sim import InyectoraVirtual
from .opcua_adapter import AdaptadorOpcUa


class ErrorFlujo(Exception):
    """Acción no permitida en el estado actual del flujo (la UI la muestra tal cual)."""


class Simulacion:
    def __init__(self, store, ingesta, gateway, cliente="demo", planta="planta1", maquina="iny-01",
                 puerto_opcua=4860, molde_id="molde-A", objetivo=60.0, material="PP"):
        self.store, self.ing, self.gw = store, ingesta, gateway
        self.c, self.p, self.m = cliente, planta, maquina
        self.molde_id, self.objetivo, self.material = molde_id, objetivo, material
        self.maq = InyectoraVirtual(puerto_opcua)
        self.escenario = "uniforme"       # estado FÍSICO del molde
        self.desactualizada = False       # el molde cambió después de la última termografía
        self.contador_cam = 0
        self.lock = asyncio.Lock()
        self.adaptador = None

    async def iniciar(self):
        await self.maq.iniciar()
        self.adaptador = AdaptadorOpcUa(self.gw, f"opc.tcp://127.0.0.1:{self.maq.puerto}/opinsys", self.c, self.p, self.m)
        await self.adaptador.conectar()
        await self._pub("contexto", {"molde_id": self.molde_id, "material": self.material, "temp_objetivo_molde_c": self.objetivo})

    async def detener(self):
        if self.adaptador:
            await self.adaptador.desconectar()
        await self.maq.detener()

    async def _pub(self, tipo, payload):
        ev = events.nuevo_evento(tipo, self.c, self.p, self.m, payload)
        await asyncio.get_running_loop().run_in_executor(None, self.gw.publicar, ev)

    def _actual(self):
        cs = self.store.ciclos()
        return cs[0] if cs else None

    def _frame_fisico(self, seed):
        return thermal_sim.generar_frame(self.escenario, 24, 32, self.objetivo, seed=seed)

    # ---------- estado para la UI ----------
    async def estado(self):
        actual = self._actual()
        d = self.store.ciclo(actual["ciclo_id"], con_frame=True) if actual else None
        defecto = self.store.ultimo_evento(d["ciclo_id"], "defecto") if d else None
        forzado = bool(d) and any(e["tipo"] == "alarma" for e in d["eventos"])
        hist = []
        for c in self.store.ciclos()[:15]:
            df = self.store.ultimo_evento(c["ciclo_id"], "defecto")
            ci = self.store.ultimo_evento(c["ciclo_id"], "ciclo")
            hist.append({**c, "resultado": df["payload"] if df else None,
                         "parametros": ci["payload"]["parametros"] if ci else None})
        return {
            "molde_id": self.molde_id, "material": self.material, "objetivo_c": self.objetivo,
            "escenarios": list(thermal_sim.ESCENARIOS), "escenario_fisico": self.escenario,
            "termografia_desactualizada": self.desactualizada,
            "parametros": await self.maq.parametros(),
            "ciclo": d, "defecto": defecto["payload"] if defecto else None, "disparo_forzado": forzado,
            "historial": hist, "receta": self.store.receta(self.molde_id, con_frame=True),
            "pasarelas": self.store.pasarelas(),
        }

    # ---------- acciones del técnico ----------
    async def set_escenario(self, esc):
        if esc not in thermal_sim.ESCENARIOS:
            raise ErrorFlujo(f"escenario desconocido: {esc}")
        self.escenario = esc
        actual = self._actual()
        if actual and actual["estado"] in ("listo_para_disparo", "bloqueado_termico"):
            self.desactualizada = True    # hay que volver a capturar

    async def capturar(self):
        async with self.lock:
            previos = len(self.store.ciclos())
            self.contador_cam += 1
            cam = camera_adapter.CamaraSimulada(self.escenario, self.objetivo)
            frame = self._frame_fisico(seed=1000 + self.contador_cam).tolist()
            ev = camera_adapter.a_evento(cam, frame, self.molde_id, self.c, self.p, self.m)
            await asyncio.get_running_loop().run_in_executor(None, self.gw.publicar, ev)
            if not await esperar(lambda: len(self.store.ciclos()) > previos, 10):
                raise ErrorFlujo("el backend no abrió el ciclo (¿bus caído?)")
            self.desactualizada = False
            c = self._actual()
            self.maq.termico = self.store.ciclo(c["ciclo_id"])["analisis"]   # el molde real tiene este estado
            return c

    async def disparar(self, forzar=False):
        async with self.lock:
            c = self._actual()
            if not c:
                raise ErrorFlujo("Primero captura la termografía: la cámara inicia el ciclo.")
            if self.desactualizada:
                raise ErrorFlujo("El molde cambió desde la última termografía: captura una nueva.")
            if c["estado"] == "bloqueado_termico":
                if not forzar:
                    raise ErrorFlujo("Disparo bloqueado: el molde no está apto. Corrige la térmica o fuerza el disparo (queda registrado).")
                await self._pub("alarma", {"codigo": "FORZADO-TERMICO", "severidad": "aviso",
                                           "mensaje": "El técnico forzó el disparo con el molde no apto"})
            elif c["estado"] != "listo_para_disparo":
                raise ErrorFlujo("Este ciclo ya se disparó: captura una nueva termografía para el siguiente.")
            await self.maq.ciclo()
            if not await esperar(lambda: self.store.ultimo_evento(c["ciclo_id"], "ciclo") is not None, 10):
                raise ErrorFlujo("no llegó el evento de fin de ciclo")
            return {"ciclo_id": c["ciclo_id"]}

    async def evaluar(self, modo="manual", resultado="ok", tipo_defecto=None, severidad="media", notas=""):
        async with self.lock:
            c = self._actual()
            if not c or c["estado"] != "disparado":
                raise ErrorFlujo("No hay pieza que evaluar: dispara primero.")
            if modo == "auto":     # inspección simulada: usa la "verdad" de la máquina virtual
                real = json.loads(await self.maq.n_real.read_value())
                resultado, tipo_defecto, severidad = real["resultado"], real.get("tipo_defecto"), real.get("severidad", "media")
            payload = {"resultado": resultado}
            if resultado == "defecto":
                if not tipo_defecto:
                    raise ErrorFlujo("Indica el tipo de defecto.")
                payload.update(tipo_defecto=tipo_defecto, severidad=severidad)
            if notas:
                payload["notas"] = notas
            await self._pub("defecto", payload)
            if not await esperar(lambda: self.store.ciclo(c["ciclo_id"])["estado"] in ("receta_validada", "ajuste_propuesto"), 10):
                raise ErrorFlujo("el backend no respondió a la evaluación")
            return self.store.ciclo(c["ciclo_id"])

    async def aplicar(self, parametro, valor, desde_recomendacion=False):
        if parametro not in self.maq.nodos:
            raise ErrorFlujo(f"parámetro desconocido: {parametro}")
        if desde_recomendacion:
            self.adaptador.origen[parametro] = "recomendacion_aceptada"
        await self.maq.nodos[parametro].write_value(float(valor))   # el técnico en el HMI (la IA no escribe)
        await asyncio.sleep(0.3)

    async def reiniciar(self):
        self.escenario, self.desactualizada = "uniforme", False
        self.maq.termico = None
        for k, v in self.maq.modelo["parametros_iniciales"].items():
            await self.maq.nodos[k].write_value(float(v))
        await asyncio.sleep(0.6)           # deja pasar los cambio_parametro de la restauración
        self.store.reset()
        self.ing.objetivos.clear()
        await self._pub("contexto", {"molde_id": self.molde_id, "material": self.material, "temp_objetivo_molde_c": self.objetivo})
