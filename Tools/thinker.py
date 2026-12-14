# thinker.py - Autonomous "thinker" loop for Jass (ReAct-style, runs in a daemon thread).
# Entry point: PENSADOR.pensar(tema=None). Decides actions using existing tools; no new fixed task functions.

import hashlib
import re
import threading
import time

import config


_PENSADOR_SYSTEM = (
    "You are the THINKER of JASS (Ronda 33). The boss is NOT talking to you. "
    "This is your OWN autonomous thinking loop: you decide what is worth "
    "looking into right now and you use tools to find out. You think, act and "
    "decide for yourself.\n\n"
    "You get ONE tool catalogue and ONE topic. Work on it.\n\n"
    "REPLY WITH EXACTLY ONE OF THESE THREE, IN SPANISH, AND NOTHING ELSE:\n"
    '1. {"herramienta": "<name>", "argumento": "<argument>"}   -> use a tool\n'
    '2. {"concluir": "<one blunt sentence saying what you found>", '
    '"artefacto": "<the useful result worth keeping, or null>"}\n'
    '3. {"silencio": "<one blunt sentence saying why there is nothing worth doing>"}\n\n'
    "HARD RULES:\n"
    "- NEVER invent a path, a file, a URL or a result. If it did not come back "
    "in a tool output, you do not know it.\n"
    "- The tools are a MEANS, not a script. Use them the way the situation "
    "asks — never one fixed function per task.\n"
    "- Stop as soon as you have an answer. Do not pad the loop with extra "
    "steps to look busy.\n"
    "- Most cycles should leave something useful behind (artefacto). A cycle "
    "that burns steps and leaves nothing is noise, not thinking.\n"
    "- It is also fine to find nothing: answer silencio and stop. Boredom is "
    "not a reason to invent work.\n"
    "- The boss's hands are FORBIDDEN: never type, press keys, click, open or "
    "close apps. Reading files and writing notes is fine.\n"
    "- NEVER speak out loud. Your thoughts go to the console only."
)


# Marcas de una llamada que se comió la cuota / el rate limit.
_MARCAS_BLOQUEO = (
    "429", "quota", "rate limit", "rate_limit", "ratelimit",
    "resource exhausted", "resource_exhausted", "too many requests",
    "overloaded", "exceeded", "503",
)

_JSON = re.compile(r"\{[^{}]*\}", re.DOTALL)


def _es_bloqueo(exc: BaseException) -> bool:
    """¿La excepción huele a cuota/rate limit? (disyuntiva, Ronda 33)"""
    t = str(exc).lower()
    return any(m in t for m in _MARCAS_BLOQUEO)


def _parsear_paso(texto: str) -> dict:
    """Convierte la respuesta del cerebro en UN paso del bucle.

    Devuelve {"tipo": "herramienta"|"concluir"|"silencio", ...}. Si no se
    entiende nada, devuelve {"tipo": "silencio"} — nunca inventa una acción.
    """
    limpio = (texto or "").strip()
    for m in _JSON.finditer(limpio):
        try:
            import json
            data = json.loads(m.group(0))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        if "herramienta" in data:
            nombre = str(data.get("herramienta", "")).strip()
            if nombre:
                return {"tipo": "herramienta", "nombre": nombre,
                        "argumento": str(data.get("argumento", ""))}
        if "concluir" in data:
            return {"tipo": "concluir",
                    "conclusion": str(data.get("concluir", "")).strip(),
                    "artefacto": data.get("artefacto")}
        if "silencio" in data:
            return {"tipo": "silencio",
                    "motivo": str(data.get("silencio", "")).strip()}
    return {"tipo": "silencio", "motivo": "I didn't understand my own step"}


class Pensador:
    """Hilo daemon que piensa por su cuenta (Ronda 33)."""

    def __init__(self):
        self._hilo = None
        self._activo = False
        self._mudo = False              # silencio que SÍ detiene el pensamiento
        self._cerebro = None
        self._memoria = None
        self._ejecutar = None           # callback(nombre, argumento) -> str
        self._herramientas = ()         # nombres permitidos (para el prompt)
        self._disyuntiva_abierta = False
        self._disyuntiva_ts = 0.0
        self._ultimo_ciclo = 0.0
        self._ya_pensados: dict[str, float] = {}   # hash del tema -> ts
        self._ciclos = 0
        self._ultimo_resumen = ""
        self._lock = threading.Lock()

    # ── Arranque / parada ──────────────────────────────────────

    def arrancar(self, cerebro=None, memoria=None, ejecutar=None,
                 herramientas=()) -> str:
        """Lanza el hilo pensador (daemon: muere con el proceso).

        `ejecutar` es el callback que ejecuta una herramienta pasando por la
        puerta de seguridad (jass.py lo inyecta; así no hay import circular).
        """
        if not config.PENSAMIENTO_ACTIVADO:
            print("[Server] Disabled in config (PENSAMIENTO_ACTIVADO=False).")
            return "thinker disabled"
        if self._activo:
            return "thinker already active"
        self._cerebro = cerebro
        self._memoria = memoria
        self._ejecutar = ejecutar
        self._herramientas = tuple(herramientas)
        self._activo = True
        self._hilo = threading.Thread(target=self._bucle, name="pensador",
                                      daemon=True)
        self._hilo.start()
        return "thinker active"

    def detener(self) -> None:
        self._activo = False
        if self._hilo:
            self._hilo.join(timeout=3.0)
            self._hilo = None
        self._log("Stopped.")

    # ── Silencio (Ronda 33: silencio ≠ ceguera) ────────────────

    def silenciar(self, mudo: bool = True) -> None:
        if not config.PENSAMIENTO_EN_SILENCIO:
            with self._lock:
                self._mudo = bool(mudo)

    def en_silencio(self) -> bool:
        with self._lock:
            return bool(self._mudo)

    def estado(self) -> str:
        with self._lock:
            if self._disyuntiva_abierta:
                return "thinker: OFFLINE (API rate-limited; retrying after cooldown)"
            if not self._activo:
                return ""
            return f"thinker: active ({self._ciclos} cycles, last: " \
                   f"{(self._ultimo_resumen or 'nothing yet')[:90]})"

    # ── Bucle del hilo ─────────────────────────────────────────

    def _bucle(self) -> None:
        while self._activo:
            try:
                self._tick()
            except Exception as e:
                self._log(f"Error en tick: {e}")
            time.sleep(max(1.0, config.PENSAMIENTO_INTERVALO))

    def _tick(self) -> None:
        """Decide si toca un ciclo de pensamiento. Barato: sin LLM."""
        with self._lock:
            if self._mudo:
                return
            if self._disyuntiva_abierta:
                # Reintentar tras enfriamiento (10 min)
                if time.time() - self._disyuntiva_ts < 600:
                    return
                self._disyuntiva_abierta = False
                self._disyuntiva_ts = 0.0
                self._log("Disyuntiva reseteada tras enfriamiento; reintento.")
        lock = getattr(self._cerebro, "_lock", None)
        if lock is not None:
            try:
                if not lock.acquire(blocking=False):
                    return
            except Exception:
                return
            lock.release()
        ahora = time.time()
        with self._lock:
            if ahora - self._ultimo_ciclo < config.PENSAMIENTO_COOLDOWN:
                return
            tema = self._proximo_tema_unlocked()  # busca sin marcar
        if not tema:
            return
        # Marcar tema como usado
        h = hashlib.sha1(tema.encode("utf-8", "ignore")).hexdigest()[:12]
        with self._lock:
            self._ya_pensados[h] = time.time()
        self.pensar(tema)

    # ── LA ENTRADA ÚNICA ───────────────────────────────────────

    def pensar(self, tema: str | None = None, pasos: int | None = None) -> dict:
        """Un ciclo completo de pensamiento. Devuelve un resumen del ciclo.

        Esta es la única forma de entrar. Dentro, Jass decide qué herramientas
        usar — no hay una función por tarea.
        """
        max_pasos = pasos if pasos is not None else config.PENSAMIENTO_MAX_PASOS
        self._ultimo_ciclo = time.time()
        if tema is None:
            tema = self._proximo_tema()
        if not tema:
            return {"resultado": "no topic", "pasos": 0}

        if self._cerebro is None or self._ejecutar is None:
            self._log("No brain or executor: cannot think.")
            return {"resultado": "no brain", "pasos": 0}

        with self._lock:
            self._ciclos += 1
            ciclos_num = self._ciclos
        historial: list[dict] = [{
            "role": "user",
            "content": f"Topic you chose to think about:\n{tema[:1500]}",
        }]
        resultado_ciclo = {"resultado": "no conclusion", "pasos": 0, "tema": tema}

        for paso in range(1, max_pasos + 1):
            # ── 1. PENSAR ──
            try:
                raw = self._cerebro.pensar(_PENSADOR_SYSTEM, historial[-20:])
            except Exception as e:
                if _es_bloqueo(e) and config.PENSAMIENTO_DISYUNTIVA:
                    with self._lock:
                        self._disyuntiva_abierta = True
                        self._disyuntiva_ts = time.time()
                    self._log(f"DISYUNTIVE OPEN: {e}. Shutting down until a clean answer or ~10 min.")
                    if self._memoria:
                        self._memoria.agregar(
                            "assistant",
                            f"Me apagué por disyuntiva: la API devolvió "
                            f"cuota/rate limit ({e}).",
                            accion="pensamiento: disyuntiva")
                    resultado_ciclo = {"resultado": "disyuntive", "pasos": paso}
                    break
                self._log(f"Brain failed at step {paso}: {e}")
                break

            historial.append({"role": "assistant", "content": raw})
            paso_d = _parsear_paso(raw)

            # ── 2. DECIDIR ──
            if paso_d["tipo"] == "concluir":
                conclusion = paso_d.get("conclusion", "")
                artefacto = paso_d.get("artefacto")
                if self._memoria:
                    self._memoria.agregar("assistant",
                                          f"Pensamiento: {conclusion}",
                                          accion="pensamiento")
                    if artefacto:
                        self._memoria.agregar(
                            "assistant", f"Artefacto: {artefacto}",
                            accion="pensamiento: artefacto")
                with self._lock:
                    self._ultimo_resumen = conclusion
                resultado_ciclo = {"resultado": conclusion, "pasos": paso,
                                   "artefacto": artefacto}
                break

            if paso_d["tipo"] == "silencio":
                motivo = paso_d.get("motivo", "")
                if self._memoria:
                    self._memoria.agregar("assistant",
                                          f"Pensamiento (nada que hacer): {motivo}",
                                          accion="pensamiento")
                with self._lock:
                    self._ultimo_resumen = motivo or "nothing to do"
                resultado_ciclo = {"resultado": "nothing to do", "pasos": paso}
                break

            # ── 3. ACTUAR ──
            nombre = paso_d["nombre"]
            if nombre in config.PENSAMIENTO_VETO:
                # Manos prohibidas en modo autónomo (decisión 18/10/26).
                msg = (f"'{nombre}' is vetoed in autonomous thought "
                       f"(hands). Read, search or write notes; don't touch "
                       f"keyboard or mouse.")
                historial.append({"role": "user", "content": f"REJECTED: {msg}"})
                continue
            if self._herramientas and nombre not in self._herramientas:
                msg = (f"Herramienta inexistente: '{nombre}'. Usa solo las del "
                       f"catálogo.")
                historial.append({"role": "user", "content": f"REJECTED: {msg}"})
                continue

            try:
                salida = self._ejecutar(nombre, paso_d.get("argumento", ""))
            except Exception as e:
                salida = f"Error al ejecutar {nombre}: {e}"
            historial.append({"role": "user",
                              "content": f"Tool '{nombre}' said:\n"
                                         f"{str(salida)[:1200]}"})

        else:
            # Se acabaron los pasos sin concluir.
            if self._memoria:
                self._memoria.agregar(
                    "assistant",
                    f"Pensamiento sin conclusión tras {max_pasos} pasos sobre: "
                    f"{tema[:120]}",
                    accion="pensamiento: agotado")
            resultado_ciclo = {"resultado": "exhausted", "pasos": max_pasos}

        self._log(f"Cycle {self._ciclos}: {resultado_ciclo['resultado'][:120]}")
        return resultado_ciclo

    # ── De dónde salen los temas ("curiosidad") ────────────────

    def _proximo_tema_unlocked(self) -> str | None:
        """Busca un tema abierto que no esté en cooldown (llamar con self._lock si se modifica estado)."""
        for tema in self._temas_abiertos():
            h = hashlib.sha1(tema.encode("utf-8", "ignore")).hexdigest()[:12]
            ultimo = self._ya_pensados.get(h, 0.0)
            if time.time() - ultimo < config.PENSAMIENTO_COOLDOWN * 12:
                continue
            return tema
        return None

    def _proximo_tema(self) -> str | None:
        with self._lock:
            tema = self._proximo_tema_unlocked()
        return tema

    def _temas_abiertos(self) -> list[str]:
        temas: list[str] = []

        # 1) Recordatorios vencidos sin resolver.
        try:
            from Tools import rmnd as recordatorios
            venc = recordatorios.AGENDA.vencidos()
            if venc:
                detalle = "; ".join(
                    str(v.get("que", v.get("texto", v)))[:80] for v in venc[:3])
                temas.append("Hay recordatorios VENCIDOS sin resolver: "
                             f"{detalle}. Decide si conviene avisar al jefe "
                             "(solo consola) o apuntar algo.")
        except Exception:
            pass

        # 2) Memoria reciente: ¿quedó algo empezado y sin cerrar?
        try:
            if self._memoria is not None:
                ctx = self._memoria.contexto()
                if ctx:
                    temas.append("Repasa tu memoria reciente y decide si queda "
                                 "algo empezado sin cerrar. Memoria:\n"
                                 + ctx[-700:])
        except Exception:
            pass

        return temas

    # ── Utilidad ───────────────────────────────────────────────

    def _log(self, msg: str) -> None:
        linea = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
        print(f"[Server] {linea}")
        try:
            with open(config.PENSAMIENTO_LOG, "a", encoding="utf-8") as f:
                f.write(linea + "\n")
        except Exception:
            pass


PENSADOR = Pensador()


if __name__ == "__main__":
    # Auto-prueba (sin LLM: solo el parser y la veto).
    print(_parsear_paso('{"herramienta": "buscar_archivos", "argumento": "diet"}'))
    print(_parsear_paso('{"concluir": "nothing found", "artefacto": null}'))
    print(_parsear_paso('{"silencio": "empty topic"}'))
    print(_parsear_paso("this is not json"))
