"""Sobre común de eventos, validación con JSON Schema y temas MQTT."""
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA_VERSION = "1.0"
_SCHEMA = json.loads((Path(__file__).parent.parent / "schemas" / "evento.schema.json").read_text())
_VALIDATOR = Draft202012Validator(_SCHEMA)

TIPOS = _SCHEMA["properties"]["tipo"]["enum"]


class EventoInvalido(ValueError):
    pass


def validar(evento: dict) -> dict:
    errores = sorted(_VALIDATOR.iter_errors(evento), key=lambda e: list(e.path))
    if errores:
        e = errores[0]
        ruta = "/".join(str(p) for p in e.path) or "(raíz)"
        raise EventoInvalido(f"{ruta}: {e.message}")
    return evento


def nuevo_evento(tipo, cliente, planta, maquina, payload, ciclo_id=None, ts=None) -> dict:
    ev = {
        "schema_version": SCHEMA_VERSION,
        "event_id": str(uuid.uuid4()),
        "tipo": tipo,
        "ts": ts or datetime.now(timezone.utc).isoformat(),
        "cliente": cliente,
        "planta": planta,
        "maquina": maquina,
        "ciclo_id": ciclo_id,
        "payload": payload,
    }
    return validar(ev)


def tema(cliente, planta, maquina, tipo) -> str:
    return f"opinsys/{cliente}/{planta}/{maquina}/{tipo}"


TEMA_SUSCRIPCION = "opinsys/+/+/+/+"
