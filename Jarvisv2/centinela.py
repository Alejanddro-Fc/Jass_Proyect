# centinela.py - Ronda 23 (09/10/26): Jarvis en segundo plano
# Mientras Jarvis está activo, un hilo vigila la pantalla y los recursos SIN
# robar el foco, sin mover el mouse y sin hablar a menos que sea necesario:
#   1. Cada CENTINELA_INTERVALO (5 s) mira qué hay en el monitor.
#   2. Cuando la pantalla cambia (o cada CENTINELA_ANALISIS_CADA) manda una
#      captura pequeña al cerebro para entender qué está haciendo el jefe.
#   3. Si un programa acapara CPU/RAM de forma SOSTENIDA, Jarvis PREGUNTA
#      por voz antes de cerrar nada ("con solicitud", como pidió Aaron) y
#      solo actúa si el jefe responde que sí.
#   4. Nunca interrumpe si estás jugando, si no hay nadie en el teclado,
#      si estás hablando con Jarvis o si ya interrumpió demasiado en 1 h.
# El estado resultante se inyecta al prompt principal (jarvis.py) para que
# Jarvis "sepa" qué pasa en pantalla aunque no le hayan hablado: así puede
# responder con criterio cuando el jefe le habla sin contexto, y sugerir
# (solo sugerir, nunca actuar sin orden) cosas útiles.

import ctypes
import hashlib
import json
import re
import threading
import time
from datetime import datetime

import config


# ── Utilidades puras (testeables sin tocar la PC) ─────────────────────────

def _nombre_proceso(proc_info: dict) -> str:
    """Nombre de proceso en minúsculas para comparar con la lista negra."""
    name = (proc_info.get("name") or "").strip().lower()
    exe = (proc_info.get("exe") or "").replace("\\", "/").split("/")[-1].lower()
    if not name and exe:
        name = exe
    if name.endswith(".exe"):
        name = name[:-4]
    return name


def _esta_protegido(proc_info: dict) -> bool:
    """¿Este proceso NO se puede proponer cerrar? (sistema, antivirus, el
    propio Jarvis y las apps del jefe: VSCode y Obsidian)."""
    nombre = _nombre_proceso(proc_info)
    protegidos = {p.lower() for p in config.CENTINELA_PROTEGIDOS}
    if nombre in protegidos:
        return True
    # También protege por nombre exacto del .exe (por si la lista tiene .exe)
    exe = (proc_info.get("exe") or "").replace("\\", "/").split("/")[-1].lower()
    return exe in protegidos or f"{nombre}.exe" in protegidos


def _parsear_confirmacion(texto: str | None) -> bool:
    """¿El jefe respondió SÍ a la pregunta de cerrar algo?"""
    if not texto:
        return False
    t = texto.strip().lower()
    sies = ("si", "sí", "yes", "yeah", "yep", "dale", "hazlo", "cierra",
            "mata", "ok", "okay", "claro", "adelante")
    return any(s in t for s in sies)


def _dentro_presupuesto(marcas: list[float], hora: float, maximo: int) -> bool:
    """¿Queda presupuesto para interrumpir? Podar viejas y contar."""
    ahora = time.time()
    vigentes = [t for t in marcas if ahora - t < hora * 3600]
    marcas[:] = vigentes
    return len(vigentes) < maximo


def _exe_de_proceso(proc_info: dict) -> str:
    """exe (o nombre) del proceso, en minúsculas, para el log."""
    exe = (proc_info.get("exe") or "").replace("\\", "/").split("/")[-1].lower()
    return exe or (proc_info.get("name") or "?").lower()


def _extraer_json(texto: str) -> dict | None:
    """Saca el primer objeto JSON de la respuesta de visión (tolerante)."""
    for m in re.finditer(r"\{[^{}]*\}", texto or "", re.DOTALL):
        try:
            d = json.loads(m.group(0))
            if isinstance(d, dict):
                return d
        except json.JSONDecodeError:
            continue
    return None


# ── Comentario al abrirse una ventana nueva (ronda 25, 11/10/26) ──────────
# Aaron: "cuando se abra una ventana nueva, que comente algo (un chiste, una
# observación, lo que sea)". Helpers PUROS (testeables sin tocar la PC).

# Frases de respaldo si el cerebro no está o falla (sin gastar API).
_PLANTILLAS_VENTANA = (
    "Ah, {app}. Bold choice, boss.",
    "I see {app} just opened. Noted, boss.",
    "{app} is up now, boss. Very well.",
    "Opening {app}, are we? As you wish, boss.",
    "{app}, hm. Interesting timing, boss.",
    "There goes {app}. I'll keep an eye on it, boss.",
    "{app} it is. Anything else, boss?",
)


def _app_de_titulo(titulo: str) -> str:
    """Ronda 25: nombre 'de app' de un título de ventana, para el comentario.
    Los títulos suelen ser 'Documento - App' o 'Pestaña - App'; se toma el
    ÚLTIMO segmento (la app). Si no hay ' - ', se usa el título tal cual."""
    t = (titulo or "").strip()
    if not t:
        return ""
    if " - " in t:
        ultimo = t.split(" - ")[-1].strip()
        if ultimo:
            return ultimo[:40]
    return t[:40]


def _es_ventana_comentable(titulo: str) -> bool:
    """Ronda 25: ¿merece un comentario este título? Filtra ruido: vacíos/cortos
    y las ventanas de sistema de CENTINELA_VENTANA_IGNORAR (substring, minús.)."""
    t = (titulo or "").strip()
    if len(t) < 3:
        return False
    bajo = t.lower()
    for ruido in config.CENTINELA_VENTANA_IGNORAR:
        if ruido in bajo:
            return False
    return True


# ── El centinela ──────────────────────────────────────────────────────────

class Centinela:
    def __init__(self):
        self._hilo = None
        self._activo = False
        self._lock = threading.Lock()
        # Estado compartido con el bucle principal
        self._estado = {}            # última foto del mundo (dict compacto)
        self._sugerencias = []       # sugerencias del análisis de visión
        self._observaciones = []     # últimas incidencias (para memoria)
        self.en_conversacion = False  # True mientras el jefe le habla (no pisar mic)
        self._confirmacion_pendiente = None  # R23.1: pregunta de cierre esperando
                                             # respuesta del jefe POR SU CHAT
        # Internos del bucle
        self._procs = {}             # pid -> psutil.Process (para CPU por delta)
        self._vigilados = {}         # exe -> {"conteo": n, "desde": ts, "ultima_pregunta": ts}
        self._interrupciones = []    # timestamps de preguntas por voz (presupuesto)
        self._ultima_captura_hash = None
        self._ultima_analisis = 0.0
        self._cerebro = None
        self._memoria = None
        # Ronda 25: comentario al ABRIRSE una ventana nueva
        self._ventanas_vistas = None       # {hwnd: título} del ciclo anterior
        self._ultima_broma = 0.0           # último comentario de ventana nueva
        self._comentarios_ventana = []     # presupuesto de comentarios por hora
        self._silencio_ventanas_hasta = 0.0  # no comentar antes de este instante
        # Ronda 26: silencio TOTAL por orden del jefe (standby) — el centinela
        # no habla NADA (ni comentarios de ventana ni avisos de acaparadores).
        self._mudo = False

    # ── Arranque / parada ──────────────────────────────────────

    def arrancar(self, cerebro=None, memoria=None) -> str:
        """Lanza el hilo observador (daemon: muere con el proceso)."""
        if not config.CENTINELA_ACTIVADO:
            print("[centinela] Desactivado en config (CENTINELA_ACTIVADO=False).")
            return "centinela desactivado"
        if self._activo:
            return "centinela ya activo"
        self._cerebro = cerebro
        self._memoria = memoria
        self._activo = True
        self._hilo = threading.Thread(target=self._bucle, name="centinela", daemon=True)
        self._hilo.start()
        self._log("Arrancado (intervalo %.1f s, análisis cada %.1f s)."
                  % (config.CENTINELA_INTERVALO, config.CENTINELA_ANALISIS_CADA))
        return "centinela activo"

    def detener(self) -> None:
        self._activo = False
        if self._hilo:
            self._hilo.join(timeout=3.0)
            self._hilo = None
        self._log("Detenido.")

    # ── API para el bucle principal ─────────────────────────────

    def estado(self) -> str:
        """Bloque corto para el system prompt: qué está pasando AHORA."""
        with self._lock:
            e = dict(self._estado)
        if not e:
            return ""
        partes = [
            f"ventana: '{e.get('ventana', '?')}'",
            f"persona: {e.get('persona', '?')}",
        ]
        if e.get("jugando"):
            partes.append("jugando a pantalla completa")
        if e.get("idle_s") is not None:
            partes.append(f"idle {e['idle_s']} s")
        top = e.get("top_cpu", [])
        if top:
            partes.append("top CPU: " + ", ".join(f"{n} {v:.0f}%" for n, v in top[:3]))
        mem = e.get("top_mem", [])
        if mem:
            partes.append("top RAM: " + ", ".join(f"{n} {v:.0f} MB" for n, v in mem[:2]))
        return " | ".join(partes)

    def sugerencias(self) -> list[str]:
        """Sugerencias del análisis de visión (para que Jarvis las MENCIONE
        si vienen a cuento — nunca actuar sin orden del jefe)."""
        with self._lock:
            return list(self._sugerencias)

    # ── Bucle interno ───────────────────────────────────────────

    def _bucle(self) -> None:
        while self._activo:
            t0 = time.time()
            try:
                self._ciclo()
            except Exception as e:
                self._log(f"Error en ciclo: {e}")
            dur = time.time() - t0
            time.sleep(max(0.5, config.CENTINELA_INTERVALO - dur))

    # ── Un ciclo (cada 5 s) ─────────────────────────────────────

    def _ciclo(self) -> None:
        # 1) Estado barato (Win32, sin captura)
        ventana, jugando, idle_s = self._estado_ventana()
        # 2) Procesos y acaparamiento
        top_cpu, top_mem, acaparadores = self._escanear_procesos()
        # 3) Vigilancia de acaparadores (preguntar antes de cerrar)
        if acaparadores and not jugando:
            self._vigilar_acaparadores(acaparadores, idle_s)
        # 4) Comentario al ABRIRSE una ventana nueva (Ronda 25)
        self._vigilar_ventanas_nuevas(jugando, idle_s)
        # 5) Análisis de visión (solo si cambió la pantalla y con tope)
        self._analizar_pantalla(ventana, jugando)
        # 6) Publicar estado
        with self._lock:
            self._estado = {
                "ventana": ventana[:60], "jugando": jugando, "idle_s": idle_s,
                "persona": "jugando" if jugando else ("ausente" if idle_s and idle_s > config.CENTINELA_IDLE_MAX else "presente"),
                "top_cpu": top_cpu, "top_mem": top_mem,
            }

    # ── Estado de la ventana (Win32 puro, barato) ───────────────

    def _estado_ventana(self):
        user32 = ctypes.windll.user32
        titulo = "?"
        try:
            h = user32.GetForegroundWindow()
            if h:
                n = user32.GetWindowTextLengthW(h)
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(h, buf, n + 1)
                titulo = buf.value.strip() or "?"
        except Exception:
            pass
        jugando = False
        try:
            import manos
            jugando = manos.en_juego()
        except Exception:
            pass
        idle_s = None
        try:
            class LASTINPUTINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
            lii = LASTINPUTINFO()
            lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
            if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
                ticks = ctypes.windll.kernel32.GetTickCount()
                idle_s = max(0, int((ticks - lii.dwTime) / 1000))
        except Exception:
            pass
        return titulo, jugando, idle_s

    # ── Escaneo de procesos (psutil) ────────────────────────────

    def _escanear_procesos(self):
        import psutil
        procs_actuales = {}
        top_cpu, top_mem = [], []
        acaparadores = []
        try:
            lista = list(psutil.process_iter(["pid", "name", "exe", "memory_info"]))
        except Exception:
            return top_cpu, top_mem, acaparadores

        for p in lista:
            try:
                pid = p.info["pid"]
                prev = self._procs.get(pid)
                # Si el pid se reutilizó (otro proceso), empezar de cero
                if prev is not None:
                    try:
                        if prev.name() != p.info["name"]:
                            prev = None
                    except Exception:
                        prev = None
                cpu = p.cpu_percent(None)
                procs_actuales[pid] = p
                if not prev:
                    cpu = 0.0  # primera muestra: sin baseline (ignorar)
                mem_mb = (p.info["memory_info"] or None)
                mem_mb = round((mem_mb.rss if mem_mb else 0) / (1024 * 1024), 0)
                info = {"pid": pid, "name": p.info["name"], "exe": p.info["exe"],
                        "cpu": cpu, "mem_mb": mem_mb}
                if cpu > 1.0:
                    top_cpu.append((info["name"] or "?", cpu))
                if mem_mb > 100:
                    top_mem.append((info["name"] or "?", mem_mb))
                # ¿Acapara y es candidato a cerrar?
                if (cpu >= config.CENTINELA_CPU_UMBRAL
                        or mem_mb >= config.CENTINELA_MEM_MB_UMBRAL):
                    if not _esta_protegido(info):
                        acaparadores.append(info)
            except Exception:
                continue
        self._procs = procs_actuales
        top_cpu.sort(key=lambda x: -x[1])
        top_mem.sort(key=lambda x: -x[1])
        return top_cpu[:6], top_mem[:4], acaparadores

    # ── Vigilancia de acaparadores (preguntar antes de cerrar) ──

    def _vigilar_acaparadores(self, acaparadores: list[dict], idle_s) -> None:
        ahora = time.time()
        # Marcar cada acaparador en este ciclo
        vistos = set()
        for info in acaparadores:
            exe = _exe_de_proceso(info)
            vistos.add(exe)
            v = self._vigilados.setdefault(exe, {"conteo": 0, "desde": ahora, "ultima_pregunta": 0.0})
            v["conteo"] += 1
        # Los que dejaron de acaparar: reiniciar su contador
        for exe in list(self._vigilados):
            if exe not in vistos:
                self._vigilados[exe]["conteo"] = 0

        for info in acaparadores:
            exe = _exe_de_proceso(info)
            v = self._vigilados[exe]
            if v["conteo"] < config.CENTINELA_SOSTENIDO_CICLOS:
                continue
            # Cooldown: no repetir el MISMO proceso antes de tiempo
            if ahora - v["ultima_pregunta"] < config.CENTINELA_COOLDOWN_PROCESO:
                continue
            # Presupuesto de interrupciones por hora
            if not _dentro_presupuesto(self._interrupciones, 1.0, config.CENTINELA_INTERRUPCIONES_HORA):
                continue
            # No molestar: jugando (ya filtrado), ausente, o hablando con Jarvis
            if idle_s is not None and idle_s > config.CENTINELA_IDLE_MAX:
                self._log(f"{exe} acapara pero nadie está en el teclado (idle {idle_s}s) → solo anotado.")
                self._anotar_observacion(f"{exe} acaparando ({info['cpu']:.0f}% CPU o {info['mem_mb']:.0f} MB), jefe ausente.")
                v["ultima_pregunta"] = ahora  # no repetir hasta el cooldown
                continue
            if self.en_conversacion:
                continue
            if self._mudo:
                continue   # Ronda 26: el jefe pidió silencio total (standby)

            v["ultima_pregunta"] = ahora
            self._interrupciones.append(ahora)
            self._preguntar_y_cerrar(info, v)

    def _preguntar_y_cerrar(self, info: dict, v: dict) -> None:
        """Pregunta por VOZ y deja la confirmación PENDIENTE para que el jefe
        responda desde SU chat (teclado o voz) — el bucle principal entrega la
        respuesta a `resolver_confirmacion()`. R23.1: ya NO se abre un segundo
        micrófono desde este hilo (antes pisaba al bucle principal y hacía que
        Jarvis pareciera sordo en PowerShell)."""
        nombre = (info.get("name") or _exe_de_proceso(info)).title()
        cpu = info.get("cpu", 0.0)
        mem = info.get("mem_mb", 0)
        exe = _exe_de_proceso(info)
        if not config.CENTINELA_PREGUNTA_VOZ:
            self._log(f"PREGUNTA_VOZ=False → solo anotado: {nombre} "
                      f"(CPU {cpu:.0f}%, RAM {mem:.0f} MB).")
            self._anotar_observacion(
                f"Centinela: {nombre} acapara (CPU {cpu:.0f}%, RAM {mem:.0f} MB) y sigue abierto.")
            return

        # No apilar preguntas: si ya hay una esperando respuesta, esperar.
        with self._lock:
            if self._confirmacion_pendiente is not None:
                return
            self._confirmacion_pendiente = {
                "exe": exe, "nombre": nombre, "info": info, "desde": time.time(),
            }

        import voz
        motivo = f"{cpu:.0f}% of a CPU core" if cpu >= config.CENTINELA_CPU_UMBRAL else f"{mem:.0f} MB of RAM"
        voz.hablar_en_hilo(
            f"Boss, {nombre} is hogging resources ({motivo}). "
            "Shall I close it? Say yes or no.")
        self._log(f"Pregunta por voz: cerrar {nombre}? (esperando respuesta del jefe por su chat)")

    def confirmacion_pendiente(self) -> bool:
        """¿El centinela está esperando una respuesta del jefe?"""
        with self._lock:
            return self._confirmacion_pendiente is not None

    def resolver_confirmacion(self, texto: str | None):
        """Entrega la respuesta del jefe (desde su chat: texto o voz) a la
        pregunta pendiente. Devuelve (manejado, mensaje):
        - (False, None): no había pregunta pendiente.
        - (True, msg): la respuesta se procesó (msg hablado si se cerró algo).
        """
        with self._lock:
            pend = self._confirmacion_pendiente
            self._confirmacion_pendiente = None
        if not pend:
            return False, None
        nombre = pend["nombre"]
        if not _parsear_confirmacion(texto):
            self._log(f"{nombre}: jefe no confirmó ({texto!r}) → no cerrar.")
            return True, None
        import manos
        clave = self._clave_app(nombre, pend["info"])
        if not clave:
            self._log(f"{nombre}: sin clave de cierre conocida → no cerrar.")
            return True, None
        r = manos.cerrar_app(clave)
        ok = r.lower().startswith("closed")
        self._log(f"Cerrando {nombre} (confirmado por chat): {r}")
        v = self._vigilados.get(pend["exe"])
        if ok and v:
            v["conteo"] = 0
            self._anotar_observacion(f"Centinela: cerré {nombre} tras confirmación ({r})")
            return True, f"Done, boss. I closed {nombre}."
        self._anotar_observacion(
            f"Centinela: no pude cerrar {nombre} ({r})" if r else
            f"Centinela: no pude cerrar {nombre} (sin clave de cierre).")
        return True, None

    def _clave_app(self, nombre: str, info: dict) -> str | None:
        """Encuentra la clave de APPS (manos) para el proceso acaparador,
        por .exe del proceso o por coincidencia de nombre."""
        exe = (info.get("exe") or "").lower()
        # Buscar por el .exe del proceso en el dict APPS
        for clave, (_cmd, proc) in config.APPS.items():
            if proc.lower() == exe or proc.lower() == f"{exe}.exe".lower():
                return clave
        # Último intento: nombre del proceso sin extensión
        for clave in config.APPS:
            if clave in nombre.lower() or nombre.lower() in clave:
                return clave
        return None

    # ── Ventanas nuevas: comentar al abrirse (Ronda 25) ─────────

    def silenciar_ventanas(self, segundos: float) -> None:
        """Ronda 25: no comentar ventanas nuevas durante N segundos. El bucle
        principal lo llama al empezar una orden para que Jarvis NO comente las
        ventanas que ÉL MISMO abre al ejecutarla (abrir_app, abrir_busqueda...)."""
        self._silencio_ventanas_hasta = max(
            self._silencio_ventanas_hasta, time.time() + float(segundos))

    def silenciar_total(self, mudo: bool = True) -> None:
        """Ronda 26: mientras esté activo, el centinela NO habla NADA — ni
        comentarios de ventana nueva ni avisos de acaparadores. Se usa cuando el
        jefe le pide a Jarvis que guarde silencio ('silencio'/'vete') y se
        levanta al decir de nuevo su nombre."""
        self._mudo = bool(mudo)
        self._log(f"silenciar_total({self._mudo})")

    def esta_mudo(self) -> bool:
        """Ronda 28: ¿el jefe pidió SILENCIO TOTAL (standby)? El anunciador de
        recordatorios lo consulta para APLAZAR los avisos mientras duerme (y que
        suenen al despertar) en vez de hablar en medio del silencio."""
        return bool(self._mudo)

    def _ventanas_visibles(self) -> dict:
        """Ronda 25: {hwnd: título} de las ventanas VISIBLES con título (barato,
        Win32 puro). Sirve para detectar ventanas NUEVAS entre ciclos."""
        user32 = ctypes.windll.user32
        resultado = {}
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_int,
                                         ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lparam):
            try:
                if not hwnd or not user32.IsWindowVisible(hwnd):
                    return True
                n = user32.GetWindowTextLengthW(hwnd)
                if n <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                titulo = buf.value.strip()
                if titulo:
                    resultado[int(hwnd)] = titulo
            except Exception:
                pass
            return True

        try:
            user32.EnumWindows(WNDENUMPROC(_cb), 0)
        except Exception:
            return {}
        return resultado

    def _vigilar_ventanas_nuevas(self, jugando: bool, idle_s) -> None:
        """Ronda 25: si aparece una ventana que antes no estaba, suelta UNA
        frase corta por voz (chiste/observación). Respeta las reglas de no
        molestar: no comenta jugando/ausente/hablando contigo, ni durante el
        silencio tras una orden, ni más de una vez cada COOLDOWN/POR_HORA."""
        if not config.CENTINELA_VENTANA_COMENTAR:
            return
        actuales = self._ventanas_visibles()
        if self._ventanas_vistas is None:
            self._ventanas_vistas = actuales   # primera foto: baseline, callar
            return
        nuevas = {h: t for h, t in actuales.items()
                  if h not in self._ventanas_vistas}
        # SIEMPRE actualizar la foto: así una ventana que Jarvis abre durante una
        # orden (y que por tanto queda "vista" en silencio) no se comenta luego.
        self._ventanas_vistas = actuales
        if self._mudo:
            return   # Ronda 26: el jefe pidió silencio total (standby)
        nuevas = {h: t for h, t in nuevas.items() if _es_ventana_comentable(t)}
        if not nuevas:
            return
        ahora = time.time()
        # No molestar:
        if ahora < self._silencio_ventanas_hasta:
            return
        if jugando:
            return
        if idle_s is not None and idle_s > config.CENTINELA_IDLE_MAX:
            return
        if self.en_conversacion:
            return
        if ahora - self._ultima_broma < config.CENTINELA_VENTANA_COOLDOWN:
            return
        if not _dentro_presupuesto(self._comentarios_ventana, 1.0,
                                   config.CENTINELA_VENTANA_POR_HORA):
            return
        titulo = next(iter(nuevas.values()))   # una sola frase por ciclo
        comentario = self._comentario_ventana(titulo)
        if not comentario:
            return
        self._ultima_broma = ahora
        self._comentarios_ventana.append(ahora)
        import voz
        voz.hablar_en_hilo(comentario)
        self._log(f"Ventana nueva '{titulo[:40]}' → '{comentario}'")
        self._anotar_observacion(
            f"Centinela: se abrió '{_app_de_titulo(titulo)}' — dije: {comentario}")

    def _comentario_ventana(self, titulo: str) -> str:
        """Ronda 25: frase corta e ingeniosa al abrirse una ventana. Intenta con
        el cerebro (más vivo) y cae a plantillas si falla o está desactivado."""
        app = _app_de_titulo(titulo)
        if config.CENTINELA_VENTANA_LLM and self._cerebro:
            try:
                system = (
                    "You are JARVIS, Aaron's witty British-butler AI. A NEW "
                    f"window just opened on his PC: '{app}'. React with ONE "
                    "short, in-character line: a light joke, a dry observation "
                    "or a small helpful nudge. MAXIMUM 12 words. Plain text, "
                    "English, no markdown, never the word 'sir' (call him "
                    "'boss'). Return ONLY that line."
                )
                r = self._cerebro.pensar(
                    system, [{"role": "user", "content": f"New window: {app}"}])
                r = (str(r) if r else "").strip().strip('"').splitlines()[0].strip()
                if 3 <= len(r) <= 160:
                    import voz
                    return voz._sin_sir(r)
            except Exception as e:
                self._log(f"Comentario de ventana (LLM) falló: {e}")
        import random
        return random.choice(_PLANTILLAS_VENTANA).format(app=app or "that")

    # ── Análisis de visión (entender qué hace el jefe) ──────────

    def _analizar_pantalla(self, ventana: str, jugando: bool) -> None:
        if not self._cerebro:
            return
        ahora = time.time()
        # R23.1: throttle DURO — como máximo UNA captura/análisis cada
        # CENTINELA_ANALISIS_CADA segundos, AUNQUE la pantalla cambie.
        # (Antes "cada 25 s o si cambia la pantalla" = una llamada de visión
        # cada ~5 s, saturaba la cuota de la API y el chat no respondía.)
        if ahora - self._ultima_analisis < config.CENTINELA_ANALISIS_CADA:
            return
        self._ultima_analisis = ahora  # reserva el slot; no se vuelve a mirar
        # hasta dentro de ANALISIS_CADA s (aunque la pantalla no cambie)
        try:
            import ojos
            b64 = ojos.capturar(ancho_max=config.CENTINELA_CAPTURA_ANCHO,
                                quality=config.CENTINELA_CAPTURA_QUALITY)
        except Exception as e:
            self._log(f"Captura falló: {e}")
            return
        h = hashlib.md5(b64.encode()).hexdigest()
        if h == self._ultima_captura_hash:
            return  # la pantalla no cambió: no gastar llamada de visión
        self._ultima_captura_hash = h

        system = (
            "You are the BACKGROUND OBSERVER of a Windows PC. Look at this "
            "screenshot and describe what the user is doing. Respond with ONE "
            "compact JSON object, no markdown, no extra text: "
            "{\"actividad\": \"<3-6 words>\", "
            "\"persona\": \"libre|concentrado|jugando|ausente\", "
            "\"notas\": \"<one short phrase, empty if nothing wrong>\", "
            "\"sugerencia\": {\"accion\": \"abrir|cerrar|otro|ninguna\", "
            "\"app\": \"<app name, empty if none>\", "
            "\"porque\": \"<short reason, empty if none>\"}}"
        )
        pregunta = "What is happening on this screen right now?"
        try:
            r = self._cerebro.ver(pregunta, b64, system)
        except Exception as e:
            self._log(f"Análisis de visión falló: {e}")
            return

        d = _extraer_json(r)
        if not d:
            self._log(f"Visión sin JSON (olvido): {r[:80]}")
            return
        sugerencia = d.get("sugerencia") or {}
        accion = (sugerencia.get("accion") or "ninguna").strip().lower()
        app = (sugerencia.get("app") or "").strip()
        porque = (sugerencia.get("porque") or "").strip()
        if accion in ("abrir", "cerrar") and app:
            sugs = [s for s in self._sugerencias
                    if not (s["accion"] == accion and s["app"].lower() == app.lower())]
            sugs.insert(0, {"accion": accion, "app": app, "porque": porque})
            self._sugerencias = sugs[:3]
        notas = (d.get("notas") or "").strip()
        if notas:
            self._anotar_observacion(f"Centinela: {notas} (ventana '{ventana[:50]}')")
        self._log(f"Visón: {d.get('actividad', '?')} | persona={d.get('persona', '?')}"
                  + (f" | sugerencia={accion} {app}" if accion in ("abrir", "cerrar") else ""))

    # ── Registro ────────────────────────────────────────────────

    def _log(self, msg: str) -> None:
        linea = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
        # R23.1: por defecto NO se imprime en la consola del chat (enterraba
        # el prompt "> " cada 5 s). Solo archivo, salvo CENTINELA_LOG_CONSOLA.
        if config.CENTINELA_LOG_CONSOLA:
            print(f"[centinela] {msg}")
        try:
            with open(config.CENTINELA_LOG, "a", encoding="utf-8") as f:
                f.write(linea + "\n")
        except Exception:
            pass

    def _anotar_observacion(self, msg: str) -> None:
        """Anota en la memoria de Jarvis (con dedup de los últimos 5)."""
        with self._lock:
            if msg in self._observaciones[-5:]:
                return
            self._observaciones.append(msg)
            self._observaciones = self._observaciones[-10:]
        if self._memoria:
            try:
                self._memoria.agregar("centinela", msg, accion="centinela")
            except Exception:
                pass


# ── Instancia única compartida ────────────────────────────────────────────

SENTINELA = Centinela()

# Alias cómodo para el bucle principal (y para los tests)
centinela = SENTINELA


if __name__ == "__main__":
    # Auto-prueba de las funciones puras (sin tocar pantalla ni recursos)
    assert _parsear_confirmacion("si") is True
    assert _parsear_confirmacion("yes, close it") is True
    assert _parsear_confirmacion(None) is False
    assert _parsear_confirmacion("no") is False
    assert _esta_protegido({"name": "svchost.exe", "exe": None}) is True
    assert _esta_protegido({"name": "chrome.exe", "exe": "chrome.exe"}) is False
    assert _esta_protegido({"name": "python.exe", "exe": "python.exe"}) is True
    m = [time.time() - 100]
    assert _dentro_presupuesto(m, 1.0, 2) is True
    assert _dentro_presupuesto(m, 1.0, 1) is False
    print("centinela: auto-prueba OK")