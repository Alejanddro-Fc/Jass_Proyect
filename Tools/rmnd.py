# rmnd.py - Reminders and agenda (stores reminders, announces by voice when due)

import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import config


# ── Utilidades puras (testeables sin tocar la PC ni el reloj real) ──────────

_ACENTOS = str.maketrans("áàäâãéèëêíìïîóòöôõúùüûñç",
                         "aaaaaeeeeiiiiooooouuuunc")

_NUM_PALABRA = {
    "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
    "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11,
    "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16,
    "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20,
    "veintiuno": 21, "veintidos": 22, "veintitres": 23, "veinticuatro": 24,
    "veinticinco": 25, "treinta": 30, "cuarenta": 40, "cincuenta": 50,
    "sesenta": 60,
}


def _normalizar(texto: str) -> str:
    """Minusculas, sin acentos, un solo espacio. Solo para COMPARAR/parsear."""
    t = str(texto or "").strip().lower().translate(_ACENTOS)
    return re.sub(r"\s+", " ", t).strip()


def _a_numero(txt: str):
    """Convierte '30', '2', 'un', 'cuarenta y cinco' -> numero (float) o None."""
    s = " ".join(str(txt or "").strip().split())
    if not s:
        return None
    if re.fullmatch(r"\d+(?:[.,]\d+)?", s):
        return float(s.replace(",", "."))
    if " y " in s:
        a, _, b = s.partition(" y ")
        na, nb = _NUM_PALABRA.get(a.strip()), _NUM_PALABRA.get(b.strip())
        if na is not None and nb is not None:
            return na + nb
    return _NUM_PALABRA.get(s)


def _seg_unidad(unidad: str) -> int:
    u = (unidad or "").lower()
    if u.startswith("seg"):
        return 1
    if u.startswith("min"):
        return 60
    if u.startswith("h"):
        return 3600
    if u.startswith("dia"):
        return 86400
    return 60


def _marca(x) -> str | None:
    """'pm'/'am' a partir de 'p.m.', 'de la tarde', 'de la noche', 'am'."""
    if not x:
        return None
    x = re.sub(r"[^a-z]", "", x.lower())
    if not x:
        return None
    if "pm" in x or "tarde" in x or "noche" in x:
        return "pm"
    if "am" in x or "manana" in x:
        return "am"
    return None


def _a24(h: int, marca) -> int:
    """Pasa una hora con marca am/pm a formato 24 h."""
    if marca == "pm" and 1 <= h <= 11:
        return h + 12
    if marca == "am" and h == 12:
        return 0
    return h


def _extraer_hora(t: str):
    """Devuelve (h, m, marca) de una frase normalizada, o None."""
    # 'H:MM [am/pm/de la tarde...]'
    m = re.search(
        r"\b(\d{1,2}):(\d{1,2})\s*(am|pm|a m|p m|de la tarde|de la noche|de la manana)?",
        t)
    if m:
        return int(m.group(1)), int(m.group(2)), _marca(m.group(3))
    # 'a las H [am/pm/de la tarde...]'
    m = re.search(
        r"\ba las (\d{1,2})\s*(am|pm|a m|p m|de la tarde|de la noche|de la manana)?",
        t)
    if m:
        return int(m.group(1)), 0, _marca(m.group(2))
    # 'H am/pm' (sin 'a las')
    m = re.search(r"\b(\d{1,2})\s*(am|pm|a m|p m)\b", t)
    if m:
        return int(m.group(1)), 0, _marca(m.group(2))
    return None


def _parsear_cuando(texto: str, ahora: datetime | None = None):
    """Convierte una expresion de tiempo en espanol a timestamp (float) o None.

    Acepta (entre otras):
      - ISO: '2026-10-11 18:30', '11/10/2026 18:30'
      - relativos: 'en 30 minutos', 'en 2 horas', 'en 45 segundos',
        'en media hora', 'en un rato'
      - reloj: 'a las 17:30', 'a las 6 de la tarde', '8 am',
        'manana a las 8', 'pasado manana a las 9', 'hoy a las 20:00'
    Si no se indica dia, se elige la PROXIMA ocurrencia (si ya paso hoy, manana).
    """
    ahora = ahora or datetime.now()
    t = _normalizar(texto)
    if not t:
        return None

    # 0) Formatos absolutos
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d t%H:%M",
                "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(t, fmt).timestamp()
        except ValueError:
            pass

    # 1) 'en N unidad'
    m = re.search(
        r"\ben ([a-z0-9 ]+?) (segundos?|segs?|minutos?|mins?|horas?|dias?)\b", t)
    if not m:
        m = re.search(
            r"\ben ([a-z0-9]+) ?(segundos?|segs?|minutos?|mins?|horas?|dias?)\b", t)
    if m:
        cant, unidad = m.group(1).strip(), m.group(2)
        n = _a_numero(cant)
        if n is None and "media" in cant:
            n = 0.5
        if n is None and "rato" in t:
            n = 10
        if n is not None:
            return (ahora + timedelta(seconds=n * _seg_unidad(unidad))).timestamp()

    # 1b) 'en media hora' / 'en medio minuto' / 'en un rato'
    if "media hora" in t:
        return (ahora + timedelta(minutes=30)).timestamp()
    if re.search(r"en (medio|un) minuto", t):
        return (ahora + timedelta(minutes=1)).timestamp()
    if re.search(r"\ben (un|poco|alg[uú]n) rato\b", t):
        return (ahora + timedelta(minutes=10)).timestamp()

    # 2) Hora del reloj
    hora = _extraer_hora(t)
    if not hora:
        return None
    h, mi, marca = hora
    h = _a24(h, marca)
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None

    t_dia = re.sub(r"de la (tarde|noche|manana)", " ", t)
    base = ahora
    if re.search(r"pasado manana", t_dia):
        base = ahora + timedelta(days=2)
    elif re.search(r"\bmanana\b", t_dia):
        base = ahora + timedelta(days=1)
    objetivo = base.replace(hour=h, minute=mi, second=0, microsecond=0)
    # Sin dia explicito y ya paso hoy -> proxima ocurrencia (manana)
    if not re.search(r"\b(hoy|manana|pasado manana)\b", t_dia) and objetivo <= ahora:
        objetivo += timedelta(days=1)
    return objetivo.timestamp()


def _formatear_cuando(ts: float, ahora: datetime | None = None) -> str:
    """Texto humano: 'hoy a las 18:30', 'manana a las 08:00', '13/10 a las 09:00'."""
    ahora = ahora or datetime.now()
    dt = datetime.fromtimestamp(ts)
    if dt.date() == ahora.date():
        pref = "hoy"
    elif dt.date() == (ahora + timedelta(days=1)).date():
        pref = "manana"
    else:
        pref = dt.strftime("%d/%m")
    return f"{pref} a las {dt.strftime('%H:%M')}"


def _separar(texto: str):
    """Separa 'que | cuando'. Si falta '|', intenta ' para ' o cortar por frase de tiempo."""
    texto = str(texto or "").strip()
    if " | " in texto:
        que, _, cuando = texto.partition(" | ")
        return que.strip(), cuando.strip()
    # Delimitador explícito alternativo
    if " para " in _normalizar(texto):
        # buscar en texto original preservando mayúsculas
        idx = _normalizar(texto).find(" para ")
        # encontrar posición equivalente aproximada no trivial; más simple: usar regex
        pass
    m_para = re.search(r"(?i)\s+para\s+(en\s+\d|en\s+un|en\s+una|en\s+media|a\s+las|hoy\b|mañana\b|manana\b|pasado\s+mañana)", texto)
    if m_para and m_para.start() > 0:
        return texto[:m_para.start()].strip(" ,.-"), texto[m_para.start():].strip()
    m = re.search(r"(?i)\b(en \d|en un|en una|en media|a las|hoy|mañana|manana|pasado mañana|pasado manana)",
                  texto)
    if m and m.start() > 0:
        return texto[:m.start()].strip(" ,.-"), texto[m.start():].strip()
    return texto, ""


# ── Agenda (almacen persistente) ───────────────────────────────────────────

class Agenda:
    def __init__(self, ruta=None):
        self.ruta = Path(ruta) if ruta else config.RECORDATORIOS_FILE
        self._items: list[dict] = []
        self._next_id = 1
        self._lock = threading.Lock()
        self._cargar()

    # Persistencia atomica (archivo temporal + replace)
    def _cargar(self):
        if not self.ruta.exists():
            self._items = []
            self._next_id = 1
            return
        try:
            data = json.loads(self.ruta.read_text(encoding="utf-8"))
            if isinstance(data, list):
                self._items = data
            else:
                self._items = data.get("items", []) if isinstance(data.get("items"), list) else []
                nid = data.get("next_id")
                if isinstance(nid, int) and nid > 0:
                    self._next_id = nid
                else:
                    self._next_id = (max((int(i.get("id", 0)) for i in self._items), default=0) + 1)
        except Exception:
            self._items = []
            self._next_id = 1
        if self._next_id < 1:
            self._next_id = (max((int(i.get("id", 0)) for i in self._items), default=0) + 1)

    def _guardar(self):
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.ruta.with_name(
                f".{self.ruta.name}.{os.getpid()}.{time.time_ns()}.tmp")
            payload = {"items": self._items, "next_id": self._next_id}
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                           encoding="utf-8")
            tmp.replace(self.ruta)
        except OSError:
            try:
                payload = {"items": self._items, "next_id": self._next_id}
                self.ruta.write_text(json.dumps(payload, ensure_ascii=False),
                                     encoding="utf-8")
            except OSError:
                pass

    def _nuevo_id(self) -> int:
        nid = self._next_id
        self._next_id += 1
        return nid

    def agregar(self, que: str, cuando_ts: float) -> dict:
        """Crea un recordatorio. Devuelve la entrada creada."""
        with self._lock:
            item = {
                "id": self._nuevo_id(),
                "que": str(que).strip(),
                "cuando_ts": float(cuando_ts),
                "creado": time.time(),
                "avisado": False,
                "hecho": False,
            }
            self._items.append(item)
            self._guardar()
        return item

    def agregar_desde_texto(self, argumento: str) -> str:
        """Desde lo que escribe el cerebro: 'que | cuando' (cuando natural)."""
        argumento = str(argumento or "").strip()
        if not argumento:
            return ("Format error: use 'what | when', e.g. "
                    "'study chemistry | in 30 minutes'.")
        que, cuando = _separar(argumento)
        if not que:
            return "Format error: tell me WHAT to remind you about."
        ts = _parsear_cuando(cuando)
        if ts is None:
            return (f"Format error: I could not understand the time "
                    f"'{cuando}'. Use e.g. 'en 30 minutos', "
                    f"'a las 6 de la tarde' or 'manana a las 8'.")
        item = self.agregar(que, ts)
        return (f"Reminder #{item['id']} set for "
                f"{_formatear_cuando(ts)}: {que}.")

    def pendientes(self) -> list[dict]:
        """Recordatorios pendientes (no hechos y no avisados aún), ordenados por hora."""
        with self._lock:
            items = [dict(i) for i in self._items
                     if not i.get("hecho") and not i.get("avisado")]
        return sorted(items, key=lambda i: i.get("cuando_ts", 0))

    def vencidos(self, ahora: float | None = None) -> list[dict]:
        """Pendientes, no avisados y ya vencidos (para el anunciador)."""
        ahora = ahora if ahora is not None else time.time()
        with self._lock:
            return [dict(i) for i in self._items
                    if not i.get("hecho") and not i.get("avisado")
                    and float(i.get("cuando_ts", 0)) <= ahora]

    def _marcar(self, rid, campo: str) -> bool:
        with self._lock:
            for i in self._items:
                if int(i.get("id", -1)) == int(rid):
                    i[campo] = True
                    self._guardar()
                    return True
        return False

    def marcar_avisado(self, rid) -> bool:
        return self._marcar(rid, "avisado")

    def marcar_hecho(self, rid) -> bool:
        return self._marcar(rid, "hecho")

    def eliminar(self, rid) -> bool:
        with self._lock:
            antes = len(self._items)
            self._items = [i for i in self._items
                           if int(i.get("id", -1)) != int(rid)]
            if len(self._items) != antes:
                self._guardar()
                return True
        return False

    def lista_texto(self, ahora: datetime | None = None) -> str:
        ahora = ahora or datetime.now()
        pend = self.pendientes()
        if not pend:
            return "Your agenda is empty: no pending reminders, boss."
        lineas = [f"You have {len(pend)} pending reminder(s):"]
        for r in pend:
            if r["cuando_ts"] <= ahora.timestamp():
                estado = "DUE NOW"
            else:
                estado = _formatear_cuando(r["cuando_ts"], ahora)
            lineas.append(f"- #{r['id']}: {r['que']} - {estado}")
        return "\n".join(lineas)

    def eliminar_desde_texto(self, argumento: str) -> str:
        m = re.search(r"\d+", str(argumento or ""))
        if not m:
            return ("Format error: give the reminder number to cancel, e.g. "
                    "'cancelar_recordatorio 2'.")
        rid = int(m.group(0))
        if self.eliminar(rid):
            return f"Reminder #{rid} canceled."
        return f"Error: no reminder with number {rid}."


# ── Anunciador (hilo de fondo: avisa por voz sin robar foco) ───────────────

class Anunciador:
    def __init__(self, agenda: 'Agenda | None' = None):
        self._agenda = agenda if agenda is not None else AGENDA
        self._hilo = None
        self._activo = False
        self._memoria = None

    def arrancar(self, memoria=None) -> str:
        if not config.RECORDATORIOS_ACTIVADO:
            return "recordatorios desactivados"
        if self._activo:
            return "recordatorios ya activos"
        self._memoria = memoria
        self._activo = True
        self._hilo = threading.Thread(target=self._bucle, name="recordatorios",
                                      daemon=True)
        self._hilo.start()
        self._log("Arrancado (revisando cada %.0f s)." % config.RECORDATORIOS_INTERVALO)
        return "recordatorios activos"

    def detener(self) -> None:
        self._activo = False
        if self._hilo:
            self._hilo.join(timeout=3.0)
            self._hilo = None
        self._log("Detenido.")

    def _bucle(self) -> None:
        while self._activo:
            try:
                self._revisar()
            except Exception as e:
                self._log(f"Error en revision: {e}")
            time.sleep(max(2.0, config.RECORDATORIOS_INTERVALO))

    def _esta_en_silencio(self) -> bool:
        try:
            return bool(getattr(config, "JASS_EN_SILENCIO", False))
        except Exception:
            return False

    def _revisar(self, ahora: float | None = None) -> list:
        """Comprueba los vencidos y avisa. Devuelve la lista de eventos:
        [(estado, recordatorio)] con estado en {'avisado','aplazado','perdido'}."""
        ahora = ahora or time.time()
        eventos = []
        for r in self._agenda.vencidos(ahora):
            atraso = ahora - float(r["cuando_ts"])
            if atraso > config.RECORDATORIOS_VENTANA_ATRASO:
                self._agenda.marcar_avisado(r["id"])
                self._log(f"Perdido (> %.0f h): {r['que']}"
                          % (config.RECORDATORIOS_VENTANA_ATRASO / 3600))
                eventos.append(("perdido", r))
                continue
            if config.RECORDATORIOS_RESPETAR_SILENCIO and self._esta_en_silencio():
                # NO se marca avisado: sonara cuando el jefe despierte.
                self._log(f"Aplazado (silencio): {r['que']}")
                eventos.append(("aplazado", r))
                continue
            self._agenda.marcar_avisado(r["id"])
            frase = f"Boss, reminder: {r['que']}."
            if config.RECORDATORIOS_VOZ:
                try:
                    import voice as voz
                    voz.hablar_en_hilo(frase)
                except Exception as e:
                    self._log(f"Voz fallo: {e}")
            print(f"[recordatorio] {frase}")
            self._log(f"Avisado: {frase}")
            if self._memoria:
                try:
                    self._memoria.agregar("assistant", frase, accion="recordatorio")
                except Exception:
                    pass
            eventos.append(("avisado", r))
        return eventos

    def _log(self, msg: str) -> None:
        linea = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
        try:
            with open(config.RECORDATORIOS_LOG, "a", encoding="utf-8") as f:
                f.write(linea + "\n")
        except Exception:
            pass


# ── Instancias unicas compartidas ──────────────────────────────────────────

AGENDA = Agenda()
ANUNCIADOR = Anunciador(AGENDA)
agenda = AGENDA          # alias comodo (y para los tests)


if __name__ == "__main__":
    # Auto-prueba de las funciones puras (sin tocar la PC)
    b = datetime(2026, 10, 11, 15, 0, 0)     # 3 pm
    assert abs(_parsear_cuando("en 30 minutos", b) - (b + timedelta(minutes=30)).timestamp()) < 1
    assert abs(_parsear_cuando("en 2 horas", b) - (b + timedelta(hours=2)).timestamp()) < 1
    assert abs(_parsear_cuando("en media hora", b) - (b + timedelta(minutes=30)).timestamp()) < 1
    dt = datetime.fromtimestamp(_parsear_cuando("a las 6 de la tarde", b))
    assert dt.hour == 18 and dt.date() == b.date()
    dt = datetime.fromtimestamp(_parsear_cuando("manana a las 8", b))
    assert dt.hour == 8 and dt.date() == (b + timedelta(days=1)).date()
    dt = datetime.fromtimestamp(_parsear_cuando("a las 5", b))   # ya paso hoy
    assert dt.hour == 5 and dt.date() == (b + timedelta(days=1)).date()
    assert _parsear_cuando("blabla sin hora", b) is None
    assert _separar("estudiar quimica | en 30 minutos") == ("estudiar quimica", "en 30 minutos")
    que, cuando = _separar("beber agua a las 5")
    assert que == "beber agua" and cuando.startswith("a las")
    print("recordatorios: auto-prueba OK")
