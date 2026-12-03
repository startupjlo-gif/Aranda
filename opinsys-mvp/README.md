# Opinsys MVP — ciclo iniciado por cámara térmica

Fases 1–5 del plan: **contrato de datos**, **cámara simulada + pasarela + bus MQTT**, **backend que abre el ciclo**,
**máquina virtual OPC UA** y **sistema experto de reglas** (lazo cerrado con técnico simulado).

La termografía del molde abierto es el evento que inicia el ciclo: el backend la analiza (media, ΔT entre zonas,
zonas frías/calientes) y abre un `ciclo_id` con estado `listo_para_disparo` (molde apto) o `bloqueado_termico`.
Los eventos posteriores (ciclo, defecto, alarma…) se asocian a ese ciclo.

## Ejecutar
```bash
pip install -r requirements-dev.txt
python demo.py                       # ciclo completo sin Docker: cámara -> disparo -> defecto -> ajuste -> receta
python demo.py zona_fria 340         # escenario térmico y p_mantenimiento inicial
python -m pytest -q tests            # 31 tests
docker compose up --build            # Mosquitto + backend + pasarela/cámara (fases 1-3; la máquina OPC UA y el
                                     # técnico simulado corren por ahora con demo.py, no están en el compose)
```

## Estructura
- `schemas/evento.schema.json`: sobre común + payload de 6 tipos (`termografia, ciclo, cambio_parametro, alarma, contexto, defecto`).
- `opinsys/thermal_sim.py`: escenarios `uniforme, zona_fria, gradiente, punto_caliente, frio_general`.
- `opinsys/camera_adapter.py` + `config/camera_adapter.yaml`: adaptador cámara → modelo común (otra cámara = otro adaptador).
- `opinsys/gateway.py`: valida, publica QoS 1 en `opinsys/{cliente}/{planta}/{maquina}/{tipo}`, Last Will, cola SQLite offline.
- `opinsys/backend.py`, `store.py`, `analysis.py`: ingesta, ciclos, veredicto, recomendaciones, recetas.
  API: `/health`, `/ciclos`, `/ciclos/{id}?frame=true`, `/ciclos/{id}/recomendaciones`, `/recetas/{molde}`.
- `opinsys/machine_sim.py` + `proceso_modelo.py` + `config/proceso_modelo.yaml`: inyectora virtual OPC UA (parámetros,
  `CycleCounter` como fin de ciclo). El modelo causa-efecto es **inventado**, no un proceso validado.
- `opinsys/opcua_adapter.py`: la pasarela solo LEE (suscripción): emite `ciclo` y `cambio_parametro`.
- `opinsys/reglas.py` + `config/reglas.yaml`: reglas de ejemplo (a validar con técnicos). Sugiere UN ajuste principal
  por vez, dentro de márgenes seguros y con paso máximo; si la térmica es la causa probable, recomienda primero corregirla.
- `opinsys/escenario.py`: técnico simulado que aplica la sugerencia principal y repite hasta receta validada.

## Pendiente (fases 6–7)
UI del técnico, escenarios de fallo y multimarca (Modbus), máquina OPC UA en el compose.
Notas: sin escritura en máquina; broker anónimo solo para desarrollo (piloto: mTLS + ACL, IEC 62443);
umbrales y reglas térmicas son provisionales hasta validarlos con técnicos reales.
