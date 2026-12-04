// Ejecuta el motor JS sobre los casos generados por Python y devuelve los resultados por stdout.
const E = require("../web/engine.js");
const casos = JSON.parse(require("fs").readFileSync(process.argv[2], "utf8"));
const out = {
  config: { PROCESO: E.PROCESO, REGLAS: E.REGLAS },
  analisis: casos.frames.map((c) => E.analizar(c.frame, c.objetivo)),
  diagnostico: casos.frames.map((c) => E.diagnosticoTermico(E.analizar(c.frame, c.objetivo))[0]),
  recomendacion_termica: casos.frames.map((c) => E.recomendarTermica(E.analizar(c.frame, c.objetivo))),
  proceso: casos.proceso.map((c) => E.evaluarProceso(c.params, c.termico)),
  ajustes: casos.ajustes.map((c) => E.recomendarAjuste(c.defecto, c.params, c.termico)),
  comparacion: casos.comparaciones.map((c) => E.compararConReferencia(c.a, c.b)),
};
process.stdout.write(JSON.stringify(out));
