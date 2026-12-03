"""Persistencia SQLite del backend: eventos, ciclos y estado de pasarelas."""
import json
import sqlite3
import threading
import uuid


class Store:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS eventos(
          event_id TEXT PRIMARY KEY, tipo TEXT, ts TEXT, cliente TEXT, planta TEXT,
          maquina TEXT, ciclo_id TEXT, json TEXT);
        CREATE TABLE IF NOT EXISTS ciclos(
          ciclo_id TEXT PRIMARY KEY, cliente TEXT, planta TEXT, maquina TEXT, molde_id TEXT,
          abierto_ts TEXT, estado TEXT, veredicto TEXT, analisis TEXT, frame TEXT);
        CREATE TABLE IF NOT EXISTS pasarelas(
          clave TEXT PRIMARY KEY, estado TEXT, ts TEXT);
        """)

    def evento_existe(self, event_id):
        with self.lock:
            return self.db.execute("SELECT 1 FROM eventos WHERE event_id=?", (event_id,)).fetchone() is not None

    def guardar_evento(self, ev):
        with self.lock, self.db:
            self.db.execute("INSERT OR IGNORE INTO eventos VALUES(?,?,?,?,?,?,?,?)",
                            (ev["event_id"], ev["tipo"], ev["ts"], ev["cliente"], ev["planta"],
                             ev["maquina"], ev.get("ciclo_id"), json.dumps(ev)))

    def abrir_ciclo(self, ev, analisis):
        ciclo_id = f"C-{uuid.uuid4().hex[:8]}"
        p = ev["payload"]
        estado = "listo_para_disparo" if analisis["veredicto"] == "apto" else "bloqueado_termico"
        with self.lock, self.db:
            self.db.execute("INSERT INTO ciclos VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (ciclo_id, ev["cliente"], ev["planta"], ev["maquina"], p["molde_id"], ev["ts"],
                             estado, analisis["veredicto"], json.dumps(analisis), json.dumps(p["frame"])))
        return ciclo_id

    def ciclo_abierto(self, cliente, planta, maquina):
        with self.lock:
            r = self.db.execute("SELECT ciclo_id FROM ciclos WHERE cliente=? AND planta=? AND maquina=? "
                                "ORDER BY abierto_ts DESC LIMIT 1", (cliente, planta, maquina)).fetchone()
        return r["ciclo_id"] if r else None

    def vincular_evento(self, event_id, ciclo_id):
        with self.lock, self.db:
            self.db.execute("UPDATE eventos SET ciclo_id=? WHERE event_id=?", (ciclo_id, event_id))

    def ciclos(self):
        with self.lock:
            rows = self.db.execute("SELECT ciclo_id,cliente,planta,maquina,molde_id,abierto_ts,estado,veredicto "
                                   "FROM ciclos ORDER BY abierto_ts DESC").fetchall()
        return [dict(r) for r in rows]

    def ciclo(self, ciclo_id, con_frame=False):
        with self.lock:
            r = self.db.execute("SELECT * FROM ciclos WHERE ciclo_id=?", (ciclo_id,)).fetchone()
            if not r:
                return None
            evs = self.db.execute("SELECT tipo,ts,event_id FROM eventos WHERE ciclo_id=? ORDER BY ts", (ciclo_id,)).fetchall()
        d = dict(r)
        d["analisis"] = json.loads(d["analisis"])
        frame = json.loads(d.pop("frame"))
        if con_frame:
            d["frame"] = frame
        d["eventos"] = [dict(e) for e in evs]
        return d

    def set_pasarela(self, clave, estado, ts):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO pasarelas VALUES(?,?,?)", (clave, estado, ts))

    def pasarelas(self):
        with self.lock:
            return [dict(r) for r in self.db.execute("SELECT * FROM pasarelas").fetchall()]
