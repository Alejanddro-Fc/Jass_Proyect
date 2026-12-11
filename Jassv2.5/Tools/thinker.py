# thinker.py - Autonomous "thinker" loop for Jass (ReAct-style, runs in a daemon thread).
# Entry point: PENSADOR.pensar(tema=None). Decides actions using existing tools; no new fixed task functions.

import hashlib
import re
import threading
import time
from pathlib import Path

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
    return {"tipo": "silencio", "motivo": "no entendí mi propio paso"}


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
        self._ultimo_ciclo = 0.0
        self._ya_pensados: dict[str, float] = {}   # hash del tema -> ts
        self._ciclos = 0
        self._ultimo_resumen = ""

    # ── Arranque / parada ──────────────────────────────────────

    def arrancar(self, cerebro=None, memoria=None, ejecutar=None,
                 herramientas=()) -> str:
        """Lanza el hilo pensador (daemon: muere con el proceso).

        `ejecutar` es el callback que ejecuta una herramienta pasando por la
        puerta de seguridad (jass.py lo inyecta; así no hay import circular).
        """
        if not config.PENSAMIENTO_ACTIVADO:
            print("[pienso] Desactivado en config (PENSAMIENTO_ACTIVADO=False).")
            return "pensador desactivado"
        if self._activo:
            return "pensador ya activo"
        self._cerebro = cerebro
        self._memoria = memoria
        self._ejecutar = ejecutar
        self._herramientas = tuple(herramientas)
        self._activo = True
        self._hilo = threading.Thread(target=self._bucle, name="pensador",
                                      daemon=True)
        self._hilo.start()
        self._log("Arrancado (max %d pasos, cooldown %.0f s, %d herramientas)."
                  % (config.PENSAMIENTO_MAX_PASOS,
                     config.PENSAMIENTO_COOLDOWN, len(self._herramientas)))
        return "pensador activo"

    def detener(self) -> None:
        self._activo = False
        if self._hilo:
            self._hilo.join(timeout=3.0)
            self._hilo = None
        self._log("Detenido.")

    # ── Silencio (Ronda 33: silencio ≠ ceguera) ────────────────

    def silenciar(self, mudo: bool = True) -> None:
        """El modo silencio suprime la VOZ, no el PENSAMIENTO.

        Con PENSAMIENTO_EN_SILENCIO=True (por defecto, decisión del supervisor)
        esto NO hace nada: Jass sigue pensando mientras el jefe pidió silencio,
        y sus pensamientos siguen yendo solo a la consola. Con False, el
        silencio también detiene el pensador.
        """
        if not config.PENSAMIENTO_EN_SILENCIO:
            self._mudo = bool(mudo)

    def en_silencio(self) -> bool:
        return bool(self._mudo)

    def estado(self) -> str:
        """Bloque corto para el system prompt del chat."""
        if self._disyuntiva_abierta:
            return "thinker: OFFLINE (API rate-limited; self-disabled)"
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
        if self._mudo or self._disyuntiva_abierta:
            return
        # Prioridad del chat: si el jefe le está hablando, el pensador espera.
        # Nota (Ronda 33): el RLock de Cerebro NO tiene .locked() en Windows
        # (es _thread.RLock, sin ese método), así que se prueba a adquirirlo
        # SIN bloquear: si no se puede, el chat lo tiene ocupado.
        lock = getattr(self._cerebro, "_lock", None)
        if lock is not None:
            try:
                if not lock.acquire(blocking=False):
                    return
            except Exception:
                return
            lock.release()
        ahora = time.time()
        if ahora - self._ultimo_ciclo < config.PENSAMIENTO_COOLDOWN:
            return
        tema = self._proximo_tema()
        if not tema:
            return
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
            return {"resultado": "sin tema", "pasos": 0}

        if self._cerebro is None or self._ejecutar is None:
            self._log("Sin cerebro o sin executor: no puedo pensar.")
            return {"resultado": "sin cerebro", "pasos": 0}

        self._ciclos += 1
        historial: list[dict] = [{
            "role": "user",
            "content": f"Topic you chose to think about:\n{tema[:1500]}",
        }]
        resultado_ciclo = {"resultado": "sin concluir", "pasos": 0, "tema": tema}

        for paso in range(1, max_pasos + 1):
            # ── 1. PENSAR ──
            try:
                raw = self._cerebro.pensar(_PENSADOR_SYSTEM, historial[-20:])
            except Exception as e:
                if _es_bloqueo(e) and config.PENSAMIENTO_DISYUNTIVA:
                    self._disyuntiva_abierta = True
                    self._log(f"DISYUNTIVA ABIERTA: {e}. Me apago solo hasta "
                              f"una respuesta limpia.")
                    if self._memoria:
                        self._memoria.agregar(
                            "assistant",
                            f"Me apagué por disyuntiva: la API devolvió "
                            f"cuota/rate limit ({e}).",
                            accion="pensamiento: disyuntiva")
                    resultado_ciclo = {"resultado": "disyuntiva", "pasos": paso}
                    break
                self._log(f"El cerebro falló en el paso {paso}: {e}")
                break

            historial.append({"role": "assistant", "content": raw})
            paso_d = _parsear_paso(raw)
            print(f"[pienso] paso {paso}/{max_pasos}: "
                  f"{paso_d.get('tipo')} {str(paso_d)[:160]}")

            # ── 2. DECIDIR ──
            if paso_d["tipo"] == "concluir":
                conclusion = paso_d.get("conclusion", "")
                artefacto = paso_d.get("artefacto")
                print(f"[pienso] {conclusion}")
                if self._memoria:
                    self._memoria.agregar("assistant",
                                          f"Pensamiento: {conclusion}",
                                          accion="pensamiento")
                    if artefacto:
                        self._memoria.agregar(
                            "assistant", f"Artefacto: {artefacto}",
                            accion="pensamiento: artefacto")
                self._ultimo_resumen = conclusion
                resultado_ciclo = {"resultado": conclusion, "pasos": paso,
                                   "artefacto": artefacto}
                break

            if paso_d["tipo"] == "silencio":
                motivo = paso_d.get("motivo", "")
                print(f"[pienso] (nada que hacer) {motivo}")
                if self._memoria:
                    self._memoria.agregar("assistant",
                                          f"Pensamiento (nada que hacer): {motivo}",
                                          accion="pensamiento")
                self._ultimo_resumen = motivo or "nada que hacer"
                resultado_ciclo = {"resultado": "nada que hacer", "pasos": paso}
                break

            # ── 3. ACTUAR ──
            nombre = paso_d["nombre"]
            if nombre in config.PENSAMIENTO_VETO:
                # Manos prohibidas en modo autónomo (decisión 18/10/26).
                msg = (f"'{nombre}' está vetado en un pensamiento autónomo "
                       f"(manos). Lee, busca o escribe notas; no toques el "
                       f"teclado ni el ratón.")
                print(f"[pienso] {msg}")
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
            print(f"[pienso] ciclo agotado ({max_pasos} pasos) sin conclusión.")
            resultado_ciclo = {"resultado": "agotado", "pasos": max_pasos}

        self._log(f"Ciclo {self._ciclos}: {resultado_ciclo['resultado'][:120]}")
        return resultado_ciclo

    # ── De dónde salen los temas ("curiosidad") ────────────────

    def _proximo_tema(self) -> str | None:
        """Índice de bucles abiertos. No se inventa curiosidad: se leen los
        hilos sin cerrar (recordatorios vencidos, buzón, memoria). Evita
        repetir el mismo tema durante PENSAMIENTO_COOLDOWN * 12."""
        for tema in self._temas_abiertos():
            h = hashlib.sha1(tema.encode("utf-8", "ignore")).hexdigest()[:12]
            ultimo = self._ya_pensados.get(h, 0.0)
            if time.time() - ultimo < config.PENSAMIENTO_COOLDOWN * 12:
                continue
            self._ya_pensados[h] = time.time()
            return tema
        return None

    def _temas_abiertos(self) -> list[str]:
        temas: list[str] = []

        # 1) Recordatorios vencidos sin resolver.
        try:
            import rmnd as recordatorios
            venc = recordatorios.AGENDA.vencidos()
            if venc:
                detalle = "; ".join(
                    str(v.get("que", v.get("texto", v)))[:80] for v in venc[:3])
                temas.append("Hay recordatorios VENCIDOS sin resolver: "
                             f"{detalle}. Decide si conviene avisar al jefe "
                             "(solo consola) o apuntar algo.")
        except Exception:
            pass

        # 2) Buzón con entradas [pendiente] dirigidas a Jass.
        try:
            ruta = Path(config.BUZON_FILE)
            if ruta.exists():
                lineas = ruta.read_text(encoding="utf-8",
                                        errors="replace").splitlines()
                pend = [l for l in lineas
                        if "[pendiente]" in l.lower()
                        and ("js-" in l.lower() or "para: jass" in l.lower())]
                if pend:
                    temas.append(
                        f"El buzón tiene {len(pend)} entrada(s) [pendiente] sin "
                        f"responder. Léelas y decide si hay algo que hacer: "
                        f"{pend[0][:200]}")
        except Exception:
            pass

        # 3) Memoria reciente: ¿quedó algo empezado y sin cerrar?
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
        print(f"[pienso] {linea}")
        try:
            with open(config.PENSAMIENTO_LOG, "a", encoding="utf-8") as f:
                f.write(linea + "\n")
        except Exception:
            pass


PENSADOR = Pensador()


if __name__ == "__main__":
    # Auto-prueba (sin LLM: solo el parser y la veto).
    print(_parsear_paso('{"herramienta": "buscar_archivos", "argumento": "dieta"}'))
    print(_parsear_paso('{"concluir": "no hay nada", "artefacto": null}'))
    print(_parsear_paso('{"silencio": "tema vacio"}'))
    print(_parsear_paso("esto no es json"))
