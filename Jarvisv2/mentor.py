# mentor.py - Ronda 20 (25/09/26): el MENTOR (Copilot)
#
# Orden de Aaron: "siempre que vaya a hacer alguna orden que yo le pida, que
# te hable a ti, y te consultes SOLO en caso de que el resultado sea un error.
# Tú le darás la solución y él volverá a intentarlo sin pedirme permiso."
#
# Así que este módulo es el puente de escalado. Cuando una acción de Jarvis
# falla (error de herramienta o verificación visual PROBLEM) y ya se agotaron
# los reintentos y el cambio de método, Jarvis llama a consultar() con todo el
# contexto: la orden original del jefe, la herramienta que falló, el error
# literal, la verificación visual, el catálogo REAL de herramientas y notas
# del vault. El mentor devuelve una solución CONCRETA (herramienta + argumento)
# y Jarvis la aplica y reintenta solo.
#
# El mentor NUNCA pide permiso. Si no encuentra solución, la pregunta se deja
# en el buzón (Jarvis-Copilot/Buzon.md) para el próximo chat, y Jarvis sigue
# con el resto de la secuencia en vez de quedarse parado.

import json
import re
import time

import config

# Persona del mentor: habla como Copilot (el asistente del vault), que conoce
# las notas, el historial y las decisiones del jefe.
PERSONA_MENTOR = (
    "You are COPILOT, the vault assistant of Aaron. JARVIS, his PC assistant, "
    "is STUCK: an action failed and he cannot find another way. You know "
    "Aaron's vault (notes, history, project decisions) and you are pragmatic. "
    "Your job: give him ONE concrete next move using a tool that REALLY "
    "exists in the catalog below. "
    "Rules: "
    "(1) Reply with exactly one JSON line: "
    '{"herramienta": "<tool>", "argumento": "<concrete argument>", '
    '"motivo": "<one short sentence why>"} '
    "(2) The tool MUST be in the catalog. Never invent a tool. "
    "(3) Never repeat a method that already failed (listed as 'already "
    "tried'). "
    "(4) NEVER ask the boss for permission to try it — he wants it fixed "
    "autonomously. "
    "(5) If truly nothing can work, reply exactly: NONE"
)


def _catalogo() -> str:
    import herramientas as herr
    return ", ".join(sorted(herr.construir_herramientas()))


class _Timeout(Exception):
    pass


def _RED_SEGURA(fn, segundos: float = 8.0, _caja=None):
    """Ronda 21: ejecuta fn con un presupuesto de tiempo REAL. Sin esto, una
    red caída (o el LLM sin llave) convierte cada consulta del mentor en
    minutos de espera: fue lo que vi en vivo, 8 notas × timeout del LLM.
    Solo se permite un intento: si se cae, devuelve vacío y el mentor sigue
    con lo que tiene."""
    import threading
    if _caja is not None:
        return _caja
    _caja = []

    def _corre():
        try:
            _caja.append(fn())
        except Exception as e:
            _caja.append(f"__error__ {e}")

    t = threading.Thread(target=_corre, daemon=True)
    t.start()
    t.join(segundos)
    if t.is_alive() or not _caja:
        return ""
    v = _caja[0]
    if isinstance(v, str) and v.startswith("__error__"):
        return ""
    return v


def _contexto_vault(consulta: str) -> str:
    """Lee notas reales del vault para que el mentor no invente de la nada.
    Si el segundo cerebro no está disponible, devuelve vacío y sigue.
    Ronda 21: va con red de seguridad (un intento, 8 s) porque con el LLM caído
    `_consultar_notas` puede colgar o devolver un error tras several notas."""
    try:
        import herramientas as herr
    except Exception:
        return ""
    r = _RED_SEGURA(lambda: herr._consultar_notas(consulta))
    if r and "error" not in r[:120].lower() and r.strip():
        return r[:1200]
    return ""


def consultar_puente(orden: str, nombre: str, argumento: str, resultado: str,
                     veredicto: str, ya_probados=(), autorizado: bool = False):
    """Ronda 21: le pregunta al PUENTE (otro proceso, siempre despierto) por
    HTTP. Devuelve la solución del puente o None si no está encendido /
    no contesta / contesta tonterías."""
    if not config.PUENTE_ACTIVADO:
        return None
    import urllib.request
    import urllib.error
    ya = [list(x) for x in (ya_probados or ()) if isinstance(x, (list, tuple))
          and len(x) == 2]
    carga = {"orden": orden, "herramienta": nombre, "argumento": argumento,
             "error": str(resultado)[:400], "veredicto": veredicto or "UNKNOWN",
             "ya_probados": ya, "autorizado": bool(autorizado)}
    datos = json.dumps(carga, ensure_ascii=False).encode("utf-8")
    peticion = urllib.request.Request(
        config.PUENTE_URL, data=datos, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8",
                 "X-Puente-Token": config.PUENTE_TOKEN})
    try:
        with urllib.request.urlopen(peticion, timeout=config.PUENTE_TIMEOUT) as r:
            resp = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None          # puente apagado: el mentor local responde
    if not isinstance(resp, dict) or not resp.get("ok"):
        return None
    sol = resp.get("solucion")
    if not isinstance(sol, dict) or not sol.get("herramienta"):
        return None
    import herramientas as herr
    if sol["herramienta"] not in herr.construir_herramientas():
        return None
    return sol


SOY_PUENTE = False
"""Ronda 21: se pone True dentro del propio proceso del puente. El puente
atiende consultas usando este mismo módulo, así que si `consultar()` volviera
a llamar al puente por HTTP se llamaría a sí mismo en bucle: cada nivel
sumaba el contexto del vault y la llamada al LLM, y una consulta terminaba
tardando más de 100 s (y el log repetía la misma línea). Con esta bandera,
el puente resuelve en local y Jarvis usa el puente."""


def consultar(cerebro, orden: str, nombre: str, argumento: str,
              resultado: str, veredicto: str, ya_probados=()) -> dict | None:
    """Pide al mentor una alternativa. Devuelve
    {'herramienta','argumento','motivo'} o None si no hay solución viable.
    La solución se valida contra el catálogo REAL antes de aceptarse.
    Ronda 21: primero intenta el PUENTE (vivo, otro proceso) y, si no contesta,
    cae al mentor local (la misma llamada LLM dentro de Jarvis)."""
    if not config.MENTOR_ACTIVADO:
        return None
    if not SOY_PUENTE:
        sol_puente = consultar_puente(orden, nombre, argumento, resultado,
                                      veredicto, ya_probados)
        if sol_puente:
            print("[mentor] respuesta del PUENTE (proceso vivo)")
            return sol_puente
    ya = set(ya_probados or ())
    ya_texto = ", ".join(f"{h}({a})" for h, a in sorted(ya)) or "(only the one above)"
    vault = _contexto_vault(orden)
    user = (
        f"Boss's original order: {orden}\n"
        f"Failing action: {nombre} (arg: '{argumento}')\n"
        f"Tool said: {str(resultado)[:300]}\n"
        f"Visual check: {veredicto}\n"
        f"Already tried (do NOT repeat): {ya_texto}\n"
        f"Real tool catalog: {_catalogo()}\n"
        + (f"Relevant notes from the vault:\n{vault}\n" if vault else "")
        + "Give me the next move (JSON line or NONE):"
    )
    try:
        r = _RED_SEGURA(
            lambda: cerebro.pensar(PERSONA_MENTOR,
                                   [{"role": "user", "content": user}]),
            segundos=45.0)
    except Exception:
        return None
    if not r:
        return None
    r = str(r).strip()
    m = re.search(r"\{[^{}]*\}", r, re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if not (isinstance(data, dict) and data.get("herramienta")):
        return None
    elegida = str(data["herramienta"]).strip()
    import herramientas as herr
    if elegida not in herr.construir_herramientas():
        print(f"[mentor] '{elegida}' no está en el catálogo — solución rechazada")
        return None
    if (elegida, str(data.get("argumento", ""))) in ya:
        print(f"[mentor] '{elegida}' ya se había probado — solución rechazada")
        return None
    return {"herramienta": elegida,
            "argumento": str(data.get("argumento", "")),
            "motivo": str(data.get("motivo", ""))}


def escalar_a_buzon(cerebro, orden: str, nombre: str, resultado: str) -> str:
    """El mentor tampoco pudo. Deja la pregunta en el buzón para el próximo
    chat de Copilot, en vez de cortar la tarea. Devuelve el ID dejado."""
    if not config.MENTOR_ESCALAR_A_BUZON:
        return ""
    import herramientas as herr
    texto = (f"Orden: {orden} | falló {nombre}: "
             f"{str(resultado)[:120]} | no encontré forma de resolverlo, "
             f"ayúdame con la solución.")
    # generar un ID libre M-00X
    existentes = herr._buzon_lineas()
    n = 1
    while any(f" | M-{n:03d} | " in l for l in existentes):
        n += 1
    id_buzon = f"{config.MENTOR_ID_BASE}-{n:03d}"
    r = herr._proponer_copilot(f"{id_buzon} | {texto}")
    return id_buzon if "queued" in r.lower() else ""
