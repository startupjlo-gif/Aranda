# Opinsys MVP — ciclo iniciado por cámara térmica

Fases 1–3 del plan: **contrato de datos**, **cámara simulada + pasarela + bus MQTT**, **backend que abre el ciclo**.

La termografía del molde abierto es el evento que inicia el ciclo: el backend la analiza (media, ΔT entre zonas,
zonas frías/calientes) y abre un `ciclo_id` con estado `listo_para_disparo` (molde apto) o `bloqueado_termico`.
Los eventos posteriores (ciclo, defecto, alarma…) se asocian a ese ciclo.

## Ejecutar
```bash
pip install -r requirements-dev.txt
python demo.py              # demo sin Docker (broker embebido)
python -m pytest -q tests   # 14 tests
docker compose up --build   # Mosquitto + backend (http://localhost:8000/ciclos) + pasarela/cámara
```

## Estructura
- `schemas/evento.schema.json`: sobre común + payload de 6 tipos (`termografia, ciclo, cambio_parametro, alarma, contexto, defecto`).
- `opinsys/thermal_sim.py`: escenarios `uniforme, zona_fria, gradiente, punto_caliente, frio_general`.
- `opinsys/camera_adapter.py` + `config/camera_adapter.yaml`: adaptador cámara → modelo común (otra cámara = otro adaptador).
- `opinsys/gateway.py`: valida, publica QoS 1 en `opinsys/{cliente}/{planta}/{maquina}/{tipo}`, Last Will, cola SQLite offline.
- `opinsys/backend.py`, `store.py`, `analysis.py`: ingesta, ciclos, veredicto. API: `/health`, `/ciclos`, `/ciclos/{id}?frame=true`.

## Pendiente (fases 4–7)
Máquina simulada OPC UA, sistema experto de reglas, UI del técnico, escenarios multimarca.
Notas: sin escritura en máquina; broker anónimo solo para desarrollo (piloto: mTLS + ACL, IEC 62443);
umbrales y reglas térmicas son provisionales hasta validarlos con técnicos reales.
