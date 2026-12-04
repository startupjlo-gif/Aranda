"""El motor JS del modo navegador (web/engine.js) debe dar los mismos resultados que el Python."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from opinsys import analysis, proceso_modelo, reglas, thermal_sim

RAIZ = Path(__file__).parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node no instalado")


def iguales(a, b, ruta="", tol=0.051):
    if isinstance(a, dict):
        assert isinstance(b, dict) and set(a) == set(b), f"{ruta}: claves {sorted(a)} != {sorted(b)}"
        for k in a:
            iguales(a[k], b[k], f"{ruta}.{k}", tol)
    elif isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b), f"{ruta}: longitud {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            iguales(x, y, f"{ruta}[{i}]", tol)
    elif isinstance(a, bool) or isinstance(a, str) or a is None:
        assert a == b, f"{ruta}: {a!r} != {b!r}"
    else:
        assert abs(a - b) <= tol, f"{ruta}: {a} != {b}"


@pytest.fixture(scope="module")
def paridad(tmp_path_factory):
    base = proceso_modelo.cargar()["parametros_iniciales"]
    frames = [{"frame": thermal_sim.generar_frame(e, seed=s).tolist(), "objetivo": 60.0}
              for e in thermal_sim.ESCENARIOS for s in (1, 2, 3)]
    anal = [analysis.analizar(f["frame"], 60.0) for f in frames]
    cfg = reglas.cargar()
    proceso = [{"params": base, "termico": None}]
    proceso += [{"params": {**base, k: v}, "termico": None} for k, v in
                [("p_mantenimiento_bar", 340), ("p_mantenimiento_bar", 560), ("t_fusion_c", 205), ("t_fusion_c", 260),
                 ("t_enfriamiento_s", 9), ("p_inyeccion_bar", 700), ("p_inyeccion_bar", 1150), ("t_mantenimiento_s", 4)]]
    proceso += [{"params": base, "termico": a} for a in anal]
    ajustes = [{"defecto": d, "params": base, "termico": None} for d in list(cfg["defectos"]) + ["otro"]]
    ajustes += [{"defecto": d, "params": {**base, "t_enfriamiento_s": 40, "t_fusion_c": 260}, "termico": None}
                for d in ("deformacion", "quemaduras")]
    ajustes += [{"defecto": d, "params": base, "termico": a} for a in anal[::2]
                for d in ("deformacion", "chupados", "pieza_incompleta")]
    comps = [{"a": frames[i]["frame"], "b": frames[0]["frame"]} for i in range(0, len(frames), 4)]
    casos = {"frames": frames, "proceso": proceso, "ajustes": ajustes, "comparaciones": comps}
    ruta = tmp_path_factory.mktemp("paridad") / "casos.json"
    ruta.write_text(json.dumps(casos))
    r = subprocess.run(["node", str(RAIZ / "tests" / "js_parity.js"), str(ruta)], capture_output=True, text=True, check=True)
    esperado = {
        "analisis": anal,
        "diagnostico": [reglas.diagnostico_termico(a)[0] for a in anal],
        "recomendacion_termica": [reglas.recomendar_termica(a, cfg) for a in anal],
        "proceso": [proceso_modelo.evaluar(c["params"], c["termico"]) for c in proceso],
        "ajustes": [reglas.recomendar_ajuste(c["defecto"], c["params"], c["termico"], cfg) for c in ajustes],
        "comparacion": [analysis.comparar_con_referencia(c["a"], c["b"]) for c in comps],
    }
    return json.loads(r.stdout), esperado


def test_configuracion_embebida_igual_a_los_yaml(paridad):
    js, _ = paridad
    p, r = proceso_modelo.cargar(), reglas.cargar()
    iguales({k: p[k] for k in ("parametros_iniciales", "defectos", "termico")}, js["config"]["PROCESO"])
    iguales({k: r[k] for k in ("margenes_seguros", "defectos_con_causa_termica", "termicas", "defectos")}, js["config"]["REGLAS"])


@pytest.mark.parametrize("clave", ["analisis", "diagnostico", "recomendacion_termica", "proceso", "ajustes", "comparacion"])
def test_resultados_iguales(paridad, clave):
    js, esperado = paridad
    iguales(esperado[clave], js[clave], clave)
