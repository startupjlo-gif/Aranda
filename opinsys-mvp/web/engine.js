/* Motor de la demo en el navegador (modo independiente, p. ej. Vercel).
 * Port de: thermal_sim.py, analysis.py, reglas.py, proceso_modelo.py y del flujo de sim_control.py.
 * Reproduce la misma API que el servidor Python (/sim/*) pero en memoria: se pierde al recargar.
 * La configuración embebida debe coincidir con config/*.yaml (lo comprueba tests/test_js_parity.py). */
(function (root) {
  "use strict";

  // ---------- configuración (espejo de config/proceso_modelo.yaml y config/reglas.yaml) ----------
  const PROCESO = {
    parametros_iniciales: { t_fusion_c: 230, p_inyeccion_bar: 950, p_mantenimiento_bar: 450,
      t_mantenimiento_s: 8, t_enfriamiento_s: 18, v_inyeccion_mm_s: 60 },
    defectos: [
      { param: "p_mantenimiento_bar", min: 380, defecto: "chupados" },
      { param: "p_mantenimiento_bar", max: 520, defecto: "rebabas" },
      { param: "p_inyeccion_bar", min: 800, defecto: "pieza_incompleta" },
      { param: "p_inyeccion_bar", max: 1100, defecto: "rebabas" },
      { param: "t_fusion_c", min: 215, defecto: "pieza_incompleta" },
      { param: "t_fusion_c", max: 250, defecto: "quemaduras" },
      { param: "t_enfriamiento_s", min: 12, defecto: "deformacion" },
      { param: "t_mantenimiento_s", min: 5, defecto: "chupados" },
    ],
    termico: { delta_t_deformacion_c: 5.0, delta_t_lineas_union_c: 9.0, frio_objetivo_c: 8.0 },
  };

  const REGLAS = {
    margenes_seguros: {
      t_fusion_c: { min: 200, max: 260, paso_max_pct: 5 },
      p_inyeccion_bar: { min: 700, max: 1200, paso_max_pct: 10 },
      p_mantenimiento_bar: { min: 300, max: 600, paso_max_pct: 10 },
      t_mantenimiento_s: { min: 3, max: 15, paso_max_pct: 15 },
      t_enfriamiento_s: { min: 8, max: 40, paso_max_pct: 15 },
      v_inyeccion_mm_s: { min: 30, max: 100, paso_max_pct: 10 },
    },
    defectos_con_causa_termica: ["deformacion", "lineas_de_union", "pieza_incompleta"],
    termicas: {
      frio_general: { texto: "El molde está {delta} °C por debajo del objetivo ({objetivo} °C). Esperar a que el atemperador estabilice y repetir la termografía; si no sube, revisar la consigna del atemperador." },
      zona_fria: { texto: "Zona fría en {zonas}. Revisar caudal y posibles obstrucciones del circuito de atemperado de esa zona, y repetir la termografía antes de disparar." },
      gradiente: { texto: "Gradiente térmico entre lados del molde (ΔT {dt} °C). Comprobar el equilibrado del caudal entre los circuitos y repetir la termografía." },
      punto_caliente: { texto: "Punto caliente en {zonas}. Revisar el circuito de esa zona (caudal insuficiente o conexión cruzada) y repetir la termografía." },
    },
    defectos: {
      chupados: [
        { regla: "R-CHU-1", param: "p_mantenimiento_bar", sentido: 1, por_que: "Los chupados suelen indicar falta de compensación de contracción: más presión de mantenimiento." },
        { regla: "R-CHU-2", param: "t_mantenimiento_s", sentido: 1, por_que: "Más tiempo de mantenimiento mantiene la compensación hasta que sella la entrada." },
      ],
      rebabas: [
        { regla: "R-REB-1", param: "p_mantenimiento_bar", sentido: -1, por_que: "Las rebabas suelen venir de exceso de presión: reducir la de mantenimiento." },
        { regla: "R-REB-2", param: "p_inyeccion_bar", sentido: -1, por_que: "Reducir la presión de inyección evita abrir el molde en el llenado." },
      ],
      pieza_incompleta: [
        { regla: "R-INC-1", param: "p_inyeccion_bar", sentido: 1, por_que: "Pieza sin llenar: aumentar la presión de inyección." },
        { regla: "R-INC-2", param: "t_fusion_c", sentido: 1, por_que: "Un material más fluido llena mejor: subir la temperatura de fusión." },
      ],
      deformacion: [
        { regla: "R-DEF-1", param: "t_enfriamiento_s", sentido: 1, por_que: "La pieza sale con tensiones: más tiempo de enfriamiento antes de expulsar." },
      ],
      quemaduras: [
        { regla: "R-QUE-1", param: "t_fusion_c", sentido: -1, por_que: "Quemaduras: material sobrecalentado, bajar la temperatura de fusión." },
        { regla: "R-QUE-2", param: "v_inyeccion_mm_s", sentido: -1, por_que: "Una velocidad alta calienta por cizalla: bajarla." },
      ],
      lineas_de_union: [
        { regla: "R-LIN-1", param: "t_fusion_c", sentido: 1, por_que: "Los frentes de flujo se sueldan mal si están fríos: subir la temperatura de fusión." },
        { regla: "R-LIN-2", param: "v_inyeccion_mm_s", sentido: 1, por_que: "Subir la velocidad de inyección ayuda a que los frentes se unan calientes." },
      ],
    },
  };

  const UMBRALES = { delta_t_apto: 5.0, delta_t_dudoso: 8.0, desv_objetivo_apto: 5.0, desv_objetivo_dudoso: 8.0, desv_zona: 3.5 };
  const ESCENARIOS = ["uniforme", "zona_fria", "gradiente", "punto_caliente", "frio_general"];
  const NOMBRES_F = ["superior", "central", "inferior"];
  const NOMBRES_C = ["izquierda", "centro-izq", "centro-der", "derecha"];

  // ---------- utilidades ----------
  const r1 = (x) => Math.floor(x * 10 + 0.5) / 10;   // mismo redondeo que analysis.py
  const r2 = (x) => Math.floor(x * 100 + 0.5) / 100;
  const pyf = (x) => (Number.isInteger(x) ? x.toFixed(1) : String(x)); // como Python: 60.0, 18.5

  function mulberry32(a) {
    return function () {
      a |= 0; a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function gauss(rng) {
    let u = 0, v = 0;
    while (u === 0) u = rng();
    while (v === 0) v = rng();
    return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
  }

  // ---------- cámara térmica simulada ----------
  function generarFrame(escenario, filas, columnas, objetivo, seed, ruido) {
    filas = filas || 24; columnas = columnas || 32; objetivo = objetivo == null ? 60 : objetivo;
    ruido = ruido == null ? 0.4 : ruido;
    if (!ESCENARIOS.includes(escenario)) throw new Error("escenario desconocido: " + escenario);
    const rng = mulberry32(seed == null ? Math.floor(Math.random() * 2 ** 31) : seed);
    const cy = (filas - 1) / 2, cx = (columnas - 1) / 2, out = [];
    for (let y = 0; y < filas; y++) {
      const fila = [];
      for (let x = 0; x < columnas; x++) {
        const r = Math.sqrt(((y - cy) / filas) ** 2 + ((x - cx) / columnas) ** 2);
        let v = objetivo - 1.2 * r;
        if (escenario === "zona_fria") {
          const d = Math.sqrt((y - filas * 0.35) ** 2 + (x - columnas * 0.2) ** 2);
          v -= 22.0 * Math.exp(-((d / (columnas * 0.18)) ** 2));
        } else if (escenario === "gradiente") {
          v += -6.0 + (12.0 * x) / (columnas - 1);
        } else if (escenario === "punto_caliente") {
          const d = Math.sqrt((y - filas * 0.6) ** 2 + (x - columnas * 0.7) ** 2);
          v += 20.0 * Math.exp(-((d / (columnas * 0.16)) ** 2));
        } else if (escenario === "frio_general") {
          v -= 18.0;
        }
        v += gauss(rng) * ruido;
        fila.push(r1(v));
      }
      out.push(fila);
    }
    return out;
  }

  // ---------- análisis del termograma ----------
  function analizar(frame, objetivo, umbrales) {
    const u = Object.assign({}, UMBRALES, umbrales || {});
    const filas = frame.length, cols = frame[0].length;
    let suma = 0, mn = Infinity, mx = -Infinity;   // décimas enteras: sumas exactas (igual que analysis.py)
    frame.forEach((f) => f.forEach((v) => { suma += Math.round(v * 10); if (v < mn) mn = v; if (v > mx) mx = v; }));
    const n = filas * cols, media = suma / (10 * n);
    let ss = 0;
    frame.forEach((f) => f.forEach((v) => { ss += (v - media) ** 2; }));
    const std = Math.sqrt(ss / n);

    const zonas = [];
    for (let i = 0; i < 3; i++) {
      for (let j = 0; j < 4; j++) {
        const y0 = Math.floor((i * filas) / 3), y1 = Math.floor(((i + 1) * filas) / 3);
        const x0 = Math.floor((j * cols) / 4), x1 = Math.floor(((j + 1) * cols) / 4);
        let s = 0, c = 0;
        for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { s += Math.round(frame[y][x] * 10); c++; }
        const zm = s / (10 * c), dev = zm - media;
        let estado = "normal";
        if (dev <= -u.desv_zona) estado = "fria"; else if (dev >= u.desv_zona) estado = "caliente";
        zonas.push({ nombre: NOMBRES_F[i] + "-" + NOMBRES_C[j], fila: i, col: j, media_c: r1(zm), desviacion_c: r1(dev), estado });
      }
    }
    const zm = zonas.map((z) => z.media_c);
    const deltaT = Math.max(...zm) - Math.min(...zm);
    const desvObj = media - objetivo;

    let veredicto;
    if (deltaT <= u.delta_t_apto && Math.abs(desvObj) <= u.desv_objetivo_apto) veredicto = "apto";
    else if (deltaT <= u.delta_t_dudoso && Math.abs(desvObj) <= u.desv_objetivo_dudoso) veredicto = "dudoso";
    else veredicto = "no_apto";

    const motivos = [];
    if (Math.abs(desvObj) > u.desv_objetivo_apto) {
      motivos.push(`temperatura media ${media.toFixed(1)} °C, ${Math.abs(desvObj).toFixed(1)} °C ${desvObj > 0 ? "por encima" : "por debajo"} del objetivo (${objetivo.toFixed(1)} °C)`);
    }
    if (deltaT > u.delta_t_apto) motivos.push(`diferencia entre zonas de ${deltaT.toFixed(1)} °C (límite ${u.delta_t_apto.toFixed(1)} °C)`);
    zonas.forEach((z) => {
      if (z.estado !== "normal") motivos.push(`zona ${z.nombre} ${z.estado} (${(z.desviacion_c >= 0 ? "+" : "") + z.desviacion_c.toFixed(1)} °C)`);
    });

    return { media_c: r1(media), min_c: r1(mn), max_c: r1(mx), desviacion_estandar_c: r2(std),
      delta_t_zonas_c: r1(deltaT), desviacion_objetivo_c: r1(desvObj), objetivo_c: objetivo, zonas, veredicto, motivos };
  }

  function compararConReferencia(frame, ref) {
    let s = 0, mx = 0, n = 0;
    frame.forEach((f, y) => f.forEach((v, x) => { const d = v - ref[y][x]; s += d * d; n++; mx = Math.max(mx, Math.abs(d)); }));
    return { rmse_c: r2(Math.sqrt(s / n)), max_abs_c: r1(mx) };
  }

  // ---------- modelo de proceso (máquina virtual) ----------
  function evaluarProceso(p, termico) {
    const causas = [];
    PROCESO.defectos.forEach((r) => {
      const v = p[r.param];
      if (v == null) return;
      if (r.min != null && v < r.min) causas.push([r.defecto, (r.min - v) / r.min, `${r.param}=${v} < ${r.min}`]);
      if (r.max != null && v > r.max) causas.push([r.defecto, (v - r.max) / r.max, `${r.param}=${v} > ${r.max}`]);
    });
    const t = PROCESO.termico;
    if (termico) {
      const dt = termico.delta_t_zonas_c || 0, dev = termico.desviacion_objetivo_c || 0;
      if (dt > t.delta_t_lineas_union_c) causas.push(["lineas_de_union", (dt - t.delta_t_lineas_union_c) / 10 + 0.2, `ΔT molde ${pyf(dt)} °C`]);
      else if (dt > t.delta_t_deformacion_c) causas.push(["deformacion", (dt - t.delta_t_deformacion_c) / 10 + 0.2, `ΔT molde ${pyf(dt)} °C`]);
      if (-dev > t.frio_objetivo_c) causas.push(["pieza_incompleta", (-dev - t.frio_objetivo_c) / 20 + 0.2, `molde ${pyf(-dev)} °C bajo objetivo`]);
    }
    if (!causas.length) return { resultado: "ok", causas: [] };
    let principal = causas[0];
    causas.forEach((c) => { if (c[1] > principal[1]) principal = c; });
    const sev = principal[1] > 0.25 ? "grave" : principal[1] > 0.1 ? "media" : "leve";
    return { resultado: "defecto", tipo_defecto: principal[0], severidad: sev, causas: causas.map((c) => c[2]) };
  }

  // ---------- sistema experto ----------
  const lados = (ns) => new Set(ns.map((n) => n.split("-").slice(1).join("-").split("-")[0]));
  const disjuntos = (a, b) => { for (const x of a) if (b.has(x)) return false; return true; };

  function diagnosticoTermico(a) {
    if (a.veredicto === "apto") return ["apto", []];
    const frias = a.zonas.filter((z) => z.estado === "fria").map((z) => z.nombre);
    const calientes = a.zonas.filter((z) => z.estado === "caliente").map((z) => z.nombre);
    if (a.desviacion_objetivo_c < -8 && a.delta_t_zonas_c <= 5) return ["frio_general", []];
    if (frias.length && calientes.length && disjuntos(lados(frias), lados(calientes)) && a.delta_t_zonas_c > 5) return ["gradiente", frias.concat(calientes)];
    if (calientes.length && !frias.length) return ["punto_caliente", calientes];
    if (frias.length) {
      const muy = lados(frias).size >= 3 || (a.delta_t_zonas_c > 8 && frias.length >= 4);
      return [muy ? "gradiente" : "zona_fria", frias];
    }
    return [a.desviacion_objetivo_c < 0 ? "frio_general" : "zona_fria", []];
  }

  function recomendarTermica(a) {
    const [diag, zonas] = diagnosticoTermico(a);
    if (diag === "apto") return [];
    const texto = REGLAS.termicas[diag].texto
      .replace("{delta}", pyf(Math.abs(a.desviacion_objetivo_c))).replace("{objetivo}", pyf(a.objetivo_c))
      .replace("{zonas}", zonas.join(", ") || "varias zonas").replace("{dt}", pyf(a.delta_t_zonas_c));
    return [{ tipo: "revision", regla_id: "T-" + diag, diagnostico: diag, justificacion: texto, confianza: "media", solo_lectura: true }];
  }

  function recomendarAjuste(defecto, parametros, at) {
    let recs = [];
    if (at && at.veredicto !== "apto" && REGLAS.defectos_con_causa_termica.includes(defecto)) {
      recs = recs.concat(recomendarTermica(at));
      recs[0].justificacion = "Causa probable térmica (el molde no estaba apto al disparar). No tocar parámetros todavía. " + recs[0].justificacion;
    }
    const cand = [];
    (REGLAS.defectos[defecto] || []).forEach((c, orden) => {
      const m = REGLAS.margenes_seguros[c.param], v = parametros[c.param];
      if (v == null) return;
      const paso = (v * m.paso_max_pct) / 100;
      const nuevo = Math.min(Math.max(v + c.sentido * paso, m.min), m.max);
      if (Math.abs(nuevo - v) < 1e-9) return;
      const pos = (v - m.min) / (m.max - m.min);
      const holgura = c.sentido > 0 ? 1 - pos : pos;
      cand.push([-holgura, orden, c, v, r1(nuevo)]);
    });
    cand.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    cand.forEach(([, , c, v, nuevo], i) => {
      recs.push({ tipo: "ajuste", principal: i === 0, regla_id: c.regla, parametro: c.param, valor_actual: v,
        valor_propuesto: nuevo, justificacion: c.por_que, confianza: i === 0 ? "media" : "baja",
        solo_lectura: true, requiere_confirmacion_tecnico: true });
    });
    if (!cand.length) recs.push({ tipo: "revision", regla_id: "R-ESC", justificacion: "Ningún ajuste seguro disponible: escalar a un técnico experto.", confianza: "baja", solo_lectura: true });
    return recs;
  }

  // ---------- flujo del ciclo (equivale a sim_control.py + backend + store, en memoria) ----------
  class ErrorFlujo extends Error {}
  const copia = (o) => JSON.parse(JSON.stringify(o));
  const hex = (n) => Array.from({ length: n }, () => Math.floor(Math.random() * 16).toString(16)).join("");

  class Engine {
    constructor() { this.molde_id = "molde-A"; this.material = "PP"; this.objetivo = 60.0; this._reset(); }

    _reset() {
      this.ciclos = [];        // más reciente primero
      this.eventos = [];
      this.recs = {};          // ciclo_id -> [{motivo, recomendaciones}]
      this.receta = null;
      this.params = copia(PROCESO.parametros_iniciales);
      this.escenario = "uniforme"; this.desact = false; this.termico = null; this.cnt = 0; this.real = null;
    }

    _ev(tipo, ciclo_id, payload) {
      const ev = { tipo, ts: new Date().toISOString(), event_id: hex(12), ciclo_id, payload };
      this.eventos.push(ev); return ev;
    }
    _actual() { return this.ciclos[0] || null; }
    _ultimo(cid, tipo) { for (let i = this.eventos.length - 1; i >= 0; i--) { const e = this.eventos[i]; if (e.ciclo_id === cid && e.tipo === tipo) return e; } return null; }
    _detalle(c) {
      return Object.assign({}, copia(c), {
        eventos: this.eventos.filter((e) => e.ciclo_id === c.ciclo_id).map((e) => ({ tipo: e.tipo, ts: e.ts, event_id: e.event_id })),
        recomendaciones: copia(this.recs[c.ciclo_id] || []),
      });
    }

    estado() {
      const a = this._actual(), d = a ? this._detalle(a) : null;
      const df = a ? this._ultimo(a.ciclo_id, "defecto") : null;
      const hist = this.ciclos.slice(0, 15).map((c) => {
        const h = this._ultimo(c.ciclo_id, "defecto"), ci = this._ultimo(c.ciclo_id, "ciclo");
        return { ciclo_id: c.ciclo_id, molde_id: c.molde_id, abierto_ts: c.abierto_ts, estado: c.estado, veredicto: c.veredicto,
          resultado: h ? h.payload : null, parametros: ci ? ci.payload.parametros : null };
      });
      return {
        modo: "navegador", molde_id: this.molde_id, material: this.material, objetivo_c: this.objetivo,
        escenarios: ESCENARIOS.slice(), escenario_fisico: this.escenario, termografia_desactualizada: this.desact,
        parametros: copia(this.params), ciclo: d, defecto: df ? df.payload : null,
        disparo_forzado: !!d && d.eventos.some((e) => e.tipo === "alarma"),
        historial: hist, receta: this.receta ? copia(this.receta) : null,
        pasarelas: [{ clave: "navegador", estado: "online", ts: "" }],
      };
    }

    setEscenario(esc) {
      if (!ESCENARIOS.includes(esc)) throw new ErrorFlujo("escenario desconocido: " + esc);
      this.escenario = esc;
      const a = this._actual();
      if (a && (a.estado === "listo_para_disparo" || a.estado === "bloqueado_termico")) this.desact = true;
    }

    capturar() {
      this.cnt += 1;
      const frame = generarFrame(this.escenario, 24, 32, this.objetivo, 1000 + this.cnt + Math.floor(Math.random() * 1e6));
      const a = analizar(frame, this.objetivo);
      if (this.receta && this.receta.frame.length === frame.length) a.comparacion_receta = compararConReferencia(frame, this.receta.frame);
      const cid = "C-" + hex(8);
      const ciclo = { ciclo_id: cid, cliente: "demo", planta: "planta1", maquina: "iny-01", molde_id: this.molde_id,
        abierto_ts: new Date().toISOString(), estado: a.veredicto === "apto" ? "listo_para_disparo" : "bloqueado_termico",
        veredicto: a.veredicto, analisis: a, frame };
      this.ciclos.unshift(ciclo);
      this._ev("termografia", cid, { molde_id: this.molde_id, filas: 24, columnas: 32 });
      const recs = recomendarTermica(a);
      if (recs.length) this.recs[cid] = [{ motivo: "termografia_no_apta", recomendaciones: recs }];
      this.desact = false; this.termico = a;
    }

    disparar(forzar) {
      const c = this._actual();
      if (!c) throw new ErrorFlujo("Primero captura la termografía: la cámara inicia el ciclo.");
      if (this.desact) throw new ErrorFlujo("El molde cambió desde la última termografía: captura una nueva.");
      if (c.estado === "bloqueado_termico") {
        if (!forzar) throw new ErrorFlujo("Disparo bloqueado: el molde no está apto. Corrige la térmica o fuerza el disparo (queda registrado).");
        this._ev("alarma", c.ciclo_id, { codigo: "FORZADO-TERMICO", severidad: "aviso", mensaje: "El técnico forzó el disparo con el molde no apto" });
      } else if (c.estado !== "listo_para_disparo") {
        throw new ErrorFlujo("Este ciclo ya se disparó: captura una nueva termografía para el siguiente.");
      }
      const p = this.params;
      this.real = evaluarProceso(p, this.termico);
      this._ev("ciclo", c.ciclo_id, { numero: this.cnt, duracion_s: p.t_mantenimiento_s + p.t_enfriamiento_s + 4.0, parametros: copia(p) });
      c.estado = "disparado";
    }

    evaluar(modo, resultado, tipo_defecto, severidad, notas) {
      const c = this._actual();
      if (!c || c.estado !== "disparado") throw new ErrorFlujo("No hay pieza que evaluar: dispara primero.");
      if (modo === "auto") { resultado = this.real.resultado; tipo_defecto = this.real.tipo_defecto; severidad = this.real.severidad || "media"; }
      const payload = { resultado: resultado || "ok" };
      if (payload.resultado === "defecto") {
        if (!tipo_defecto) throw new ErrorFlujo("Indica el tipo de defecto.");
        payload.tipo_defecto = tipo_defecto; payload.severidad = severidad || "media";
      }
      if (notas) payload.notas = notas;
      const ev = this._ev("defecto", c.ciclo_id, payload);
      const params = this._ultimo(c.ciclo_id, "ciclo").payload.parametros;
      if (payload.resultado === "ok") {
        c.estado = "receta_validada";
        this.receta = { molde_id: c.molde_id, ciclo_id: c.ciclo_id, ts: ev.ts, parametros: copia(params), frame: copia(c.frame) };
      } else {
        const recs = recomendarAjuste(payload.tipo_defecto || "otro", params, c.analisis);
        (this.recs[c.ciclo_id] = this.recs[c.ciclo_id] || []).push({ motivo: "defecto:" + payload.tipo_defecto, recomendaciones: recs });
        c.estado = "ajuste_propuesto";
      }
    }

    aplicar(parametro, valor, desdeRec) {
      if (!(parametro in this.params)) throw new ErrorFlujo("parámetro desconocido: " + parametro);
      const ant = this.params[parametro], nuevo = Number(valor);
      this.params[parametro] = nuevo;
      if (ant !== nuevo) {
        const a = this._actual();
        this._ev("cambio_parametro", a ? a.ciclo_id : null, { parametro, valor_anterior: ant, valor_nuevo: nuevo,
          origen: desdeRec ? "recomendacion_aceptada" : "tecnico" });
      }
    }

    reiniciar() { this._reset(); }

    // misma superficie que la API HTTP del servidor Python
    handle(path, b) {
      b = b || {};
      try {
        switch (path) {
          case "/sim/estado": break;
          case "/sim/escenario": this.setEscenario(b.escenario); break;
          case "/sim/termografia": this.capturar(); break;
          case "/sim/disparar": this.disparar(!!b.forzar); break;
          case "/sim/evaluar": this.evaluar(b.modo || "manual", b.resultado || "ok", b.tipo_defecto, b.severidad, b.notas); break;
          case "/sim/aplicar": this.aplicar(b.parametro, b.valor, !!b.desde_recomendacion); break;
          case "/sim/reiniciar": this.reiniciar(); break;
          default: return { ok: false, json: { detail: "ruta desconocida: " + path } };
        }
        return { ok: true, json: this.estado() };
      } catch (e) {
        if (e instanceof ErrorFlujo) return { ok: false, json: { detail: e.message } };
        throw e;
      }
    }
  }

  const api = { Engine, ErrorFlujo, generarFrame, analizar, compararConReferencia, evaluarProceso,
    diagnosticoTermico, recomendarTermica, recomendarAjuste, PROCESO, REGLAS, UMBRALES };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.OpinsysEngine = api;
})(typeof window !== "undefined" ? window : globalThis);
