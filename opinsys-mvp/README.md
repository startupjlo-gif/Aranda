# Opinsys MVP — ciclo iniciado por cámara térmica

Fases 1–6 del plan: **contrato de datos**, **cámara simulada + pasarela + bus MQTT**, **backend que abre el ciclo**,
**máquina virtual OPC UA**, **sistema experto de reglas** y **UI web del técnico**.

La termografía del molde abierto es el evento que inicia el ciclo: el backend la analiza (media, ΔT entre zonas,
zonas frías/calientes) y abre un `ciclo_id` con estado `listo_para_disparo` (molde apto) o `bloqueado_termico`.
Los eventos posteriores (ciclo, defecto, alarma…) se asocian a ese ciclo.

## Ejecutar
```bash
pip install -r requirements-dev.txt
python -m opinsys.ui_app             # UI del técnico en http://localhost:8000 (todo en un proceso, broker embebido)
python demo.py                       # ciclo completo en consola, sin Docker: cámara -> disparo -> defecto -> ajuste -> receta
python demo.py zona_fria 340         # escenario térmico y p_mantenimiento inicial
python -m pytest -q tests            # 35 tests
docker compose up --build broker backend gateway   # pipeline de las fases 1-3 con Mosquitto
docker compose --profile demo up --build broker ui # demo interactiva en http://localhost:8080 (no probado en Docker)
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
- `opinsys/sim_control.py`, `ui_app.py`, `ui/index.html`: UI del técnico. Flujo guiado en 4 pasos; el disparo se bloquea con molde
  no apto (se puede forzar y queda una alarma registrada); cambiar el molde obliga a recapturar; los ajustes aceptados
  quedan con origen `recomendacion_aceptada`.
- `opinsys/escenario.py`: técnico simulado que aplica la sugerencia principal y repite hasta receta validada.

## Pendiente (fase 7)
Escenarios de fallo y multimarca (Modbus). Autenticación de la UI y mTLS en el bus antes de cualquier piloto.
Notas: sin escritura en máquina; broker anónimo solo para desarrollo (piloto: mTLS + ACL, IEC 62443);
umbrales y reglas térmicas son provisionales hasta validarlos con técnicos reales.
