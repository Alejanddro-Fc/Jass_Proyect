# jass.py - El bucle principal de Jass v2.5
# Cómo piensa (este es el "mejora" respecto a tu loop anterior):
#   1. Escucha (voz o texto)
#   2. INYECTA LA MEMORIA en el system prompt (¡aquí estaba tu bug!)
#   3. El cerebro decide: usar una herramienta (JSON) o responder (texto)
#   4. Ejecuta la herramienta y cuenta el resultado
#   5. Guarda TODO en la memoria (con dedup y límite)
#   6. Habla la respuesta
#
# Usa:  python jass.py            (modo voz)
#       python jass.py --texto    (solo teclado)

import argparse
import json
import sys
import time
import re

import config
import mem 
import brn as cer
import tools as herr
import hnds as manos
from Tools import mentor
import eyes as ojos
import voice as voz
from Tools import cnt as centinela
from Tools import rmnd as recordatorios
from Tools import thinker as pensador


def parsear_respuesta(texto: str) -> list[dict]:
    """Convierte la respuesta del LLM en una LISTA de acciones:
    - Si hay JSON con 'herramienta' -> devuelve TODOS en orden (secuencias,
      ej: abre X, espera, cierra X).
    - Si no hay ninguno -> una sola acción de hablar.
    Maneja JSON envuelto en ```json ... ```, con texto alrededor o varios
    JSON en una sola respuesta.
    """
    limpio = texto.strip()

    acciones = []
    for m in re.finditer(r"\{[^{}]*\}", limpio, re.DOTALL):
        try:
            data = json.loads(m.group(0))
            if isinstance(data, dict) and "herramienta" in data:
                acciones.append({"tipo": "herramienta", **data})
        except json.JSONDecodeError:
            continue

    if acciones:
        return acciones[:8]  # tope de seguridad: nunca más de 8 por turno

    return [{"tipo": "hablar", "texto": texto}]


def _extraer_anuncio(texto: str) -> str | None:
    """Extrae la línea 'PLAN: ...' que el cerebro antepone a sus JSONs.
    Solo mira el texto anterior al primer '{' para no confundirse con
    contenido de archivos que se crean."""
    antes = texto.split("{", 1)[0]
    m = re.search(r"(?im)^\s*PLAN[:\-]\s*(.+)$", antes)
    if not m:
        return None
    plan = m.group(1).strip()
    return plan.strip('"').strip("'") or None


# ── SILENCIO (standby) y APAGADO por voz (ronda 26, 11/10/26) ───────────────
# Orden de Aaron: si le digo que guarde silencio (o que se vaya), Jass deja
# de responder al micrófono HASTA que vuelva a decir su nombre; y para apagarlo
# hay que decirle "apágate" (ya no solo "exit"). Estos helpers son PUROS
# (no tocan audio ni hablan) para poder probarlos sin encender el micrófono.

# Normalización para COMPARAR frases de control: minúsculas, sin acentos, sin
# puntuación y con un solo espacio. "apágate." == "APÁGATE" == "apagate".
_ACENTOS = str.maketrans("áàäâãéèëêíìïîóòöôõúùüûñç",
                         "aaaaaeeeeiiiiooooouuuunc")
# El nombre de Jass (con sus homófonos, config.SILENCIO_DESPERTAR) + cortesías
# sueltas. Se deriva de config para que añadir una variante del nombre en
# config.py la convierta también en muletilla (Ronda 32, 13/10/26).
_MULETILLAS = tuple(config.SILENCIO_DESPERTAR) + ("hey", "oye", "please")
_CORTESIA = ("por favor", "please")                  # al inicio o al final


def _normalizar_orden(texto: str) -> str:
    """Prepara una frase para COMPARAR con las listas de config (no altera la
    orden que se le pasa al cerebro)."""
    t = (texto or "").strip().lower().translate(_ACENTOS)
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _limpiar_muletillas(t: str) -> str:
    """Quita cortesías ('por favor', 'jass', 'hey', 'oye') del inicio y del
    final de una frase YA normalizada: 'jass, apágate por favor' == 'apágate'."""
    for fr in _CORTESIA:                 # primero las de dos palabras
        for _ in range(3):
            if t.startswith(fr + " "):
                t = t[len(fr) + 1:]
            elif t.endswith(" " + fr):
                t = t[:-(len(fr) + 1)]
            else:
                break
    palabras = t.split()
    while palabras and palabras[0] in _MULETILLAS:
        palabras.pop(0)
    while palabras and palabras[-1] in _MULETILLAS:
        palabras.pop()
    return " ".join(palabras)


def _es_orden_silencio(texto: str) -> bool:
    """¿El jefe le pidió a Jass que se calle / se vaya? (entra en standby)."""
    return _limpiar_muletillas(_normalizar_orden(texto)) in config.SILENCIO_ACTIVAR


def _es_orden_salida(texto: str) -> bool:
    """¿El jefe pidió APAGAR a Jass? ('apágate', 'shutdown'...)."""
    return _limpiar_muletillas(_normalizar_orden(texto)) in config.SALIDA_ORDENES


def _es_despertar(texto: str) -> bool:
    """¿El jefe dijo el nombre de Jass (para salir del silencio)?"""
    palabras = set(_normalizar_orden(texto).split())
    return any(p in palabras for p in config.SILENCIO_DESPERTAR)


def _resto_tras_despertar(texto: str) -> str:
    """Quita el nombre de Jass (y cortesías sueltas) de la frase ORIGINAL y
    devuelve lo que queda, por si dijo 'Jass, abre Spotify' de una sola vez.
    Devuelve '' si solo dijo el nombre o cortesías ('Hey Jass')."""
    restante = texto or ""
    for p in config.SILENCIO_DESPERTAR:
        restante = re.sub(rf"\b{re.escape(p)}\b", " ", restante, flags=re.IGNORECASE)
    restante = restante.strip(" \t,.:;¡!¿?-\"'")
    palabras = restante.split()
    while palabras and _normalizar_orden(palabras[0]) in _MULETILLAS + _CORTESIA:
        palabras.pop(0)
    return " ".join(palabras).strip(" \t,.:;¡!¿?-\"'")


def _aviso_voz(hablando: bool) -> None:
    """Ronda 27 (11/10/26): avisa al centinela si el jefe está HABLANDO AHORA.

    Los oídos son ahora continuos (el micro queda abierto esperando tu voz), así
    que NO podemos marcar 'en_conversacion' durante toda la espera o el centinela
    nunca comentaría ventanas. Este callback lo pone a True SOLO mientras hay voz
    de verdad, y el bucle principal lo vuelve a False al terminar.
    """
    centinela.SENTINELA.en_conversacion = bool(hablando)



def _guardar_resumen_sesion(memoria, titulo: str | None = None) -> str:
    """Ronda 14 (nivel 3): al cerrar la sesión, Jass escribe en SU segundo
    cerebro una nota con lo que se habló hoy (las últimas órdenes del
    usuario), para que la memoria de largo plazo viva también en el vault
    Obsidian y no solo en memoria.json.
    Ronda 15: parámetro 'titulo' opcional — con el mismo título (la nota del
    día en el autosave) 'guardar_nota' SOBRESCRIBE el archivo, así el snapshot
    de la sesión no duplica notas."""
    try:
        recientes = [e for e in memoria._entradas[-30:]
                     if e.get("rol") == "user"]
        if not recientes:
            return "No session summary written: nothing to save."
        ordenes = "\n".join(f"- {e['texto'][:140]}" for e in recientes[-12:])
        fecha = time.strftime("%d/%m/%Y %H:%M")
        titulo = titulo or f"Sesión Jass {time.strftime('%Y-%m-%d %H-%M')}"
        contenido = (
            f"Registro automático de la sesión del {fecha}.\n\n"
            f"## Órdenes de esta sesión (últimas {min(12, len(recientes))}):\n"
            f"{ordenes}\n"
        )
        return herr._guardar_nota(f"{titulo} | {contenido}")
    except Exception as e:
        return f"Could not save the session note: {e}"


def _frase_intentos(reintentos: int) -> str:
    """Ronda 10: frase corta que dice cuántos intentos extra necesitó Jass.
    Vacía si no hubo interferencias (todo salió al primer intento)."""
    if reintentos <= 0:
        return ""
    if reintentos == 1:
        return " It took me one extra attempt, boss, but I got there."
    return f" It took me {reintentos} extra attempts, boss, but I got there."


def _resumir_tarea(orden: str, ejecutados: list, errores: list, cerebro,
                   info_crudos: list | None = None,
                   reintentos: int = 0) -> str:
    """Pide al cerebro un resumen HABLADO de la tarea: qué se hizo, en
    lenguaje natural, sin rutas ni comandos; avisa si algo falló.
    Ronda 9: si hubo errores, la VERDAD no se delega al LLM (miente o se
    inventa éxitos) — se usa una plantilla local honesta que reporta el
    fallo tal cual.
    Ronda 10: (a) si hubo interferencias, el resumen menciona cuántos
    intentos hizo; (b) si la tarea fue una INVESTIGACIÓN (info_crudos), el
    resumen cuenta lo que se encontró, no solo "task finished"."""
    if errores:
        # Honestidad forzada: mencionar QUÉ falló, sin adornos ni LLM.
        fallos = "; ".join(str(e).split(":")[0] for e in errores)
        if reintentos:
            veces = reintentos + 1
            return (f"Boss, I must report a problem. I tried {veces} "
                    f"time{'s' if veces > 1 else ''} to complete "
                    f"{' '.join(ejecutados)[:150] or 'your request'}, "
                    f"but something went wrong with: {fallos}. I stopped "
                    "before making it worse. Would you like me to try again?")
        return (f"Boss, I must report a problem. I attempted {' '.join(ejecutados)[:200] or 'carry out your request'}, "
                f"but something went wrong with: {fallos}. I stopped before "
                "making it worse. Would you like me to try again?")
    lista = "\n".join(f"- {e}" for e in ejecutados) if ejecutados else "- (nothing ran)"

    # Ronda 10: investigación → el resumen hablado cuenta LO ENCONTRADO
    if info_crudos:
        crudos = "\n\n".join(f"[{n}]\n{r[:800]}" for n, r in info_crudos)
        system = (
            "You are JASS, the personal AI assistant of Aaron. Reply in "
            "English with TWO or THREE short sentences that you will say "
            "out loud. Summarize the KEY FACTS of this research in natural "
            "language, ALWAYS including the formal result (the exact datum: "
            "temperature, number, viewers, title, name...), as a refined "
            "British butler would. No tool names, no raw links, no commands, "
            "no technical details."
        )
        user = f"Aaron asked: {orden}\n\nWhat the research found:\n{crudos[:3500]}"
        try:
            r = cerebro.pensar(system, [{"role": "user", "content": user}])
            r = str(r).strip().strip('"')
            if r:
                # Ronda 19: el prompt pide 'boss', nunca 'sir' — pero el modelo
                # a veces se cuela ('Task finished, sir.'). Normalizamos aquí
                # para que la voz y la memoria no guarden el desliz.
                return voz._sin_sir(r[:400]) + _frase_intentos(reintentos)
        except Exception:
            pass
        base = ("Boss, I completed the research. The key findings are: "
                + crudos[:200].replace("\n", " "))
        return base[:400] + _frase_intentos(reintentos)

    # Tarea normal terminada sin errores
    system = (
        "You are JASS, the personal AI assistant of Aaron. Reply in English "
        "with ONE or TWO short sentences that you will say out loud. Announce "
        "that the task is FINISHED, describe briefly WHAT was accomplished for "
        "the user in natural terms (no file paths, no command names, no "
        "internal details). Tone: refined British butler."
    )
    user = f"Aaron's order: {orden}\nWhat I executed:\n{lista}"
    try:
        r = cerebro.pensar(system, [{"role": "user", "content": user}])
        r = str(r).strip().strip('"')
        # Ronda 24.1: _sin_sir también aquí (la rama de investigación ya lo
        # aplicaba; esta rama dejaba pasar "Task finished, sir." → memoria+voz)
        return (voz._sin_sir(r[:300]) if r else "Done, boss. I finished your request.") + _frase_intentos(reintentos)
    except Exception:
        pass
    return "Done, boss. I finished your request as you asked." + _frase_intentos(reintentos)


# Ronda 22: marcas de fallo que SÍ importan. Antes Jass miraba si la salida
# contenía palabras como 'error', 'fail' o 'unknown' en CUALQUIER sitio, así
# que una herramienta que FUNCIONABA y simplemente mencionaba la palabra
# 'error' en su respuesta se declaraba fallida. En vivo (28/09/26) pasó:
# consultar_scripts listó 31 scripts con éxito y Jass lo霸主 como fallo
# porque una de las descripciones decía 'script con error...'. A partir de
# ahí todo se desvió: reintento, cambio de método, mentor, y la tarea real
# nunca se hizo.
_ERROR_POR_HERRAMIENTA = (
    "herramienta desconocida",   # no existe en el catálogo
    "error al ejecutar",         # la herramienta lanzó una excepción
    "format error",              # argumentos mal formados
    "no se pudo",                # fallo declarado por la herramienta
    # Ronda 24.1: marcas propias al INICIO de la salida. En Ronda 22 se retiró
    # 'error:' de aquí y quedó solo para textos <120 chars — pero en vivo
    # (10/10/26) comando_powershell devolvió un error largo de PowerShell que
    # SÍ empezaba por 'Error:' y Jass lo reportó como "successfully expanded
    # my search". Si la salida empieza con nuestra propia marca, ES un fallo.
    "error:",
    "i couldn't run it",         # excepción de manos.comando_powershell
    "the command timed out",     # timeout de 60 s
    "empty or too long command", # argumento vacío/oversized
)


def _parece_fallo(texto: str) -> bool:
    """Ronda 22: decide si una salida es un fallo FIABLE, sin leer palabras
    sueltas dentro del texto. Tres señales, y solo tres:
      1) la salida empieza por una marca de error conocida,
      2) la salida es muy corta y empieza por 'Error:'/'error:',
      3) el script generado terminó con 'exit code' distinto de 0.
    Todo lo demás (que la palabra 'error' aparezca en medio del texto) se
    considera ÉXITO.
    Ronda 24.1: las marcas de inicio incluyen 'error:' sin tope de longitud —
    un 'Error: Get-ChildItem...' largo es un fallo real (lo vio Aaron en vivo)."""
    t = str(texto or "").strip()
    bajo = t.lower()
    for marca in _ERROR_POR_HERRAMIENTA:
        if bajo.startswith(marca):
            return True
    if len(t) < 120 and (bajo.startswith("error:") or bajo.startswith("error ")):
        return True
    import re as _re
    m = _re.search(r"exit code:\s*(-?\d+)", bajo)
    if m and m.group(1) != "0":
        return True
    return False


# Ronda 22: herramientas 'ciegas' — solo tienen sentido como alternativa de
# OTRAS herramientas ciegas. El 28/09/26, al fallar 'ejecutar_python' para
# pegar una lista, el planificador propuso 'presionar' (pulsar una tecla): está
# en el catálogo, así que pasó la validación, y Jass fue a pulsar teclas
# en vez de resolver la tarea. Una alternativa ciega para una herramienta
# que NO es ciega es una tontería: se rechaza y se escala al mentor.
_HERRAMIENTAS_CIEGAS = ("presionar", "escribir", "clic_pos", "clic_en",
                        "foco_ventana", "maximizar_ventana", "fullscreen")


def _alternativa_tiene_sentido(fallida: str, propuesta: str) -> bool:
    """Ronda 22: coherencia mínima entre el método que falló y el propuesto."""
    if not propuesta or propuesta == fallida:
        return False
    if propuesta in _HERRAMIENTAS_CIEGAS and fallida not in _HERRAMIENTAS_CIEGAS:
        return False
    return True


def _ejecutar_con_seguridad(cerebro, herramientas: dict, nombre: str,
                           argumento: str) -> tuple[str, str | None]:
    """Ronda 22: ejecuta la herramienta y la verificación visual SIN dejar que
    una excepción tumbe a Jass. Antes, este bloque estaba fuera de todo
    try/except: el 28/09/26 Jass murió en silencio justo después de cambiar
    de método (última entrada: 'uso presionar') y no dejó ni un error, porque
    el traceback se fue a una ventana minimizada que nadie ve.
    Devuelve (resultado_texto, veredicto_o_None)."""
    try:
        resultado = ejecutar_herramienta(herramientas, nombre, argumento)
    except Exception as e:      # defensa: ejecutar_herramienta ya captura, pero
        resultado = f"Error al ejecutar {nombre}: {e}"
    try:
        veredicto = _verificar_paso(cerebro, nombre, argumento, resultado)
    except Exception as e:
        print(f"[ojos] la verificación visual de '{nombre}' falló: {e}")
        veredicto = "UNKNOWN"
    return resultado, veredicto


def ejecutar_herramienta(herramientas: dict, nombre: str, argumento: str) -> str:
    if nombre not in herramientas:
        return f"Herramienta desconocida: {nombre}"
    _, fn = herramientas[nombre]
    try:
        return str(fn(argumento))
    except Exception as e:
        return f"Error al ejecutar {nombre}: {e}"


# ── Ronda 24 (10/10/26): búsqueda con AUTOCRÍTICA ────────────────
# El problema real: Jass "buscaba" de una sola pasada y a veces daba lo
# primero que encontraba (o peor, inventaba un nombre que ni pasó por disco).
# Ahora: (1) 'buscar_archivos' solo devuelve rutas reales; (2) tras buscar,
# Jass se REVERSA a sí mismo en consola ("no creo que sea aquí", "es
# sospechoso") y, si duda, re-busca con el resultado en mano, hasta
# BUSQUEDA_REVISIONES_MAX veces. Los pensamientos son SOLO consola
# (BUSQUEDA_HABLAR_PENSAMIENTO=False → jamás se dicen en voz).

_CRITICO_SYSTEM = (
    "You are the AUTOCRITICO of JASS (Ronda 24). The boss gave one order "
    "and a file search was run. Judge the RESULT with a critical, self-"
    "doubting eye, like a detective who distrusts his own first find. "
    "SUSPICIOUS signs: result is EMPTY; it looks partial/truncated; only "
    "weak fuzzy matches; no exact-name hit; or it plainly does not answer "
    "the order. Reply with ONLY one line of JSON: "
    '{"satisfecho": true|false, "veredicto": "...", "nueva_descripcion": ""}'
    " Rules: 'veredicto' is ONE blunt sentence in SPANISH, self-critical "
    "(e.g. 'no creo que sea aqui', 'es sospechoso, buscaré mas'). If the "
    "result truly answers the order: satisfecho=true and leave "
    "nueva_descripcion empty. If NOT: satisfecho=false and put in "
    "nueva_descripcion the REFINED argument for the tool 'buscar_archivos' "
    "(more specific name words, 'texto:palabra' to search inside files, or "
    "another extension .md/.pdf). Never invent a path. Never repeat the "
    "exact same search."
)


def _json_unico(texto) -> dict | None:
    """Extrae el primer objeto JSON de un texto del crítico (Ronda 24)."""
    try:
        ini = texto.find("{")
        fin = texto.rfind("}")
        if ini == -1 or fin <= ini:
            return None
        obj = json.loads(texto[ini:fin + 1])
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _autocritica_busqueda(cerebro, herramientas, memoria, orden: str,
                          primer_resultado: str) -> list[str]:
    """Ronda 24: Jass se auto-revisa tras 'buscar_archivos'. Devuelve la
    lista de resultados de las RE-BÚSQUEDAS (sin la primera). Cada veredicto
    se imprime en consola como [pienso] ... y queda en memoria.json."""
    if not config.BUSQUEDA_REVISIONES_MAX:
        return []
    resultados: list[str] = []
    actual = primer_resultado
    for revision in range(config.BUSQUEDA_REVISIONES_MAX):
        try:
            raw = cerebro.pensar(
                _CRITICO_SYSTEM,
                [{"role": "user",
                  "content": f"Orden del jefe: {orden}\n\n"
                             f"Resultado de buscar_archivos:\n{actual[:900]}"}])
        except Exception as e:
            print(f"[pienso] no pude auto-revisar ({e})")
            break
        crit = _json_unico(raw) or {}
        veredicto = str(crit.get("veredicto", "")).strip()
        if veredicto:
            print(f"[pienso] {veredicto}")
            memoria.agregar("assistant", f"Autocrítica: {veredicto}",
                            accion="autocrítica")
            if config.BUSQUEDA_HABLAR_PENSAMIENTO:
                voz.hablar(veredicto)
        if crit.get("satisfecho", True):
            break
        nueva = str(crit.get("nueva_descripcion", "") or "").strip()
        if not nueva or nueva.lower() in ("none", "null", "n/a"):
            print("[pienso] dudo del resultado pero no tengo mejor búsqueda; me detengo.")
            break
        print(f"[re-búsqueda] buscar_archivos(\"{nueva}\") "
              f"[revisión {revision + 1}/{config.BUSQUEDA_REVISIONES_MAX}]")
        nuevo, _v = _ejecutar_con_seguridad(cerebro, herramientas,
                                            "buscar_archivos", nueva)
        resultados.append(nuevo)
        actual = nuevo
    return resultados


def _pedir_alternativa(cerebro, orden: str, nombre: str, argumento: str,
                       resultado: str, veredicto: str) -> dict | None:
    """Ronda 12: tras 2 fallos del MISMO método, Jass le pide al cerebro OTRA
    forma de lograr la misma intención (una herramienta distinta). Devuelve
    {'herramienta', 'argumento'} o None si no hay alternativa viable.
    Ronda 19: valida la alternativa contra el catálogo REAL de herramientas
    antes de aceptarla. Jass se había inventado 'listar_archivos' (4 intentos
    y parada honesta, 25/09); ahora una herramienta inexistente se rechaza con
    un aviso y se reintenta una vez acotando el catálogo."""
    system = (
        "You are the FALLBACK PLANNER of JASS. A chosen action failed TWICE "
        "and you must pick a DIFFERENT method to achieve the same goal. Reply "
        "with exactly one JSON line like "
        '{"herramienta": "...", "argumento": "..."} — a DIFFERENT tool '
        "(never repeat the failing tool). If clicking an element failed, "
        "prefer keyboard-based alternatives (foco_ventana, presionar, "
        "escribir). If a file path failed, try another path or method. "
        "If there is truly NO alternative, reply exactly: NONE"
    )
    user = (
        f"Original order: {orden}\n"
        f"Failing action: {nombre} (arg: '{argumento}')\n"
        f"Tool reported: {str(resultado)[:200]}\n"
        f"Visual check: {veredicto}\n"
        "Choose the alternative method (JSON line or NONE):"
    )
    # Ronda 19: el catálogo se pide a herramientas.construir_herramientas()
    # (fuente de verdad), no a una constante que pueda quedarse vieja.
    catalogo = ", ".join(sorted(herr.construir_herramientas()))
    for intento in range(2):
        intento_user = user if intento == 0 else (
            f"{user}\nIMPORTANT: '{data.get('herramienta')}' does not exist. "
            f"Choose one of these REAL tools only: {catalogo}. Reply again.")
        try:
            r = (cerebro.pensar(system, [{"role": "user", "content": intento_user}])
                 or "").strip()
        except Exception:
            return None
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
        if elegida == nombre:
            return None
        if elegida in herr.construir_herramientas():
            return {"herramienta": elegida,
                    "argumento": str(data.get("argumento", ""))}
        print(f"[fallback] '{elegida}' no está en el catálogo — "
              f"alternativa rechazada (intento {intento + 1})")
    return None


def _verificar_paso(cerebro, nombre: str, argumento: str, resultado: str) -> str | None:
    """
    Ronda 8: tras CADA acción, Jass se 'mira la pantalla' — captura y le
    pregunta al cerebro con visión si el efecto esperado se ve. Devuelve
    'OK', 'PROBLEM', 'UNKNOWN', o None si la verificación está desactivada
    o la acción no cambia la pantalla.
    Ronda 8.1 (19/09): en aperturas, un PROBLEM se CONFIRMA con una segunda
    foto después de VERIFICAR_VISUAL_REINTENTO segundos — solo corta si las
    dos fotos coinciden en PROBLEM (evita falsos positivos de apps lentas).
    Ronda 9.1 (19/09): fullscreen se confirma por geometría + estilo (sin
    visión); y la visión compara contra una EXPECTATIVA según la acción.
    """
    _ESPERADO = {
        "abrir_app": "the app's window is now visible on screen",
        "fullscreen": "the app covers the ENTIRE screen WITHOUT a Windows "
                      "title bar (no minimize/maximize/close buttons). The "
                      "app's OWN header (menus, arrows, search) may still be "
                      "visible — that does NOT count as a title bar",
        "maximizar_ventana": "the app's window fills the screen (it may keep "
                             "its Windows title bar)",
        "foco_ventana": "the app's window is now in front / active",
        "escribir": "the typed text appears in a focused text field",
        "presionar": "the effect of the key press is visible if a visible "
                     "effect is expected",
        "clic_en": "the click produced the expected change (menu opened, "
                   "button pressed, element selected)",
        "clic_pos": "the click produced the expected change",
    }
    if not config.VERIFICAR_VISUAL or nombre in config.VERIFICAR_VISUAL_OMITIR:
        return None

    # Ronda 9.1: fullscreen tiene chequeo LOCAL determinista (geometría +
    # estilo). Si la ventana cubre el monitor SIN barra de título de Windows,
    # ya es fullscreen real — no hace falta preguntarle al ojo (y se evita el
    # falso PROBLEM cuando Spotify mantiene su propia cabecera visible).
    if nombre == "fullscreen" and argumento:
        try:
            h = manos._main_window_handle(str(argumento).strip().lower())
            if h and manos._cubre_monitor(h) and manos._sin_barra_titulo(h):
                print("[ojos] fullscreen confirmado por geometría + estilo (sin barra de título).")
                return "OK"
        except Exception:
            pass

    def _una_foto() -> str:
        try:
            b64 = ojos.capturar()
        except Exception:
            return "UNKNOWN"
        # Expectativa según la acción: el ojo compara contra ESTO, no contra
        # una idea genérica (ronda 9.1: la cabecera propia de la app —p.ej.
        # flechas/búsqueda de Spotify— NO es una barra de título de Windows).
        esperado = _ESPERADO.get(
            nombre,
            "the action produced its expected visible effect",
        )
        pregunta = (
            f"Previous action: '{nombre}' (arg: '{argumento}'). The tool reported: "
            f"{resultado[:150]}. Expected result on screen: {esperado}. "
            "Look at the screen NOW. Did the action work? "
            "Answer with exactly ONE word: OK, PROBLEM, or UNKNOWN."
        )
        try:
            r = cerebro.ver(pregunta, b64).strip().upper()
            return r if r in ("OK", "PROBLEM", "UNKNOWN") else "UNKNOWN"
        except Exception:
            return "UNKNOWN"

    espera = config.VERIFICAR_VISUAL_ESPERA
    es_apertura = nombre in ("abrir_app", "fullscreen", "maximizar_ventana")
    if es_apertura:
        espera = max(espera, 2.5)   # apps tardan en cargar: no dar falso PROBLEM
    time.sleep(espera)
    veredicto = _una_foto()

    # Las apps lentas (Spotify...) pueden no haber pintado su ventana aún:
    # un PROBLEM en apertura se contrasta con una segunda foto.
    if veredicto == "PROBLEM" and es_apertura:
        print(f"[ojos] PROBLEM en '{nombre}' — segunda foto en "
              f"{config.VERIFICAR_VISUAL_REINTENTO:.0f} s para confirmar...")
        time.sleep(config.VERIFICAR_VISUAL_REINTENTO)
        veredicto = _una_foto()
        if veredicto in ("OK", "UNKNOWN"):
            print("[ojos] La segunda foto no lo confirma — no detengo la secuencia.")

    return veredicto


def main():
    parser = argparse.ArgumentParser(description="Jass v2.5")
    parser.add_argument("--texto", action="store_true", help="Modo solo teclado")
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print("=" * 50)
    print("   J A S S   v2.5   -  mode", "KEYBOARD" if args.texto else "VOICE + KEYBOARD")
    print("   Power down: say 'apágate' (or type 'exit')")
    print("   Quiet mode: say 'silencio' / 'vete'  —  wake me with 'Jass'")
    print("=" * 50)

    # ── Arranque de módulos ────────────────────────────────────
    memoria = mem.Memoria()
    cerebro = cer.Cerebro()
    herr.CEREBRO = cerebro                  # conecta el cerebro a ver_pantalla
    herramientas = herr.construir_herramientas()

    voz.hablar("Good evening, boss. Jass online.", sincrono=True)

    # Ronda 23: el centinela observa la pantalla y los recursos en un hilo
    # aparte mientras Jass vive. Si algo acapara, PREGUNTA antes de cerrar.
    print(centinela.SENTINELA.arrancar(cerebro, memoria))

    # Ronda 28: el anunciador de recordatorios vive en su propio hilo y avisa
    # por voz cuando algo vence — TAMBIÉN mientras el jefe juega (el aviso es
    # solo audio: no roba foco, ni mouse, ni teclado).
    print(f"[recordatorios] {recordatorios.ANUNCIADOR.arrancar(memoria)}")

    # Ronda 33: El Pensador — autonomía cognitiva. Un hilo daemon que piensa por
    # su cuenta (bucle ReAct: pensar -> herramienta -> mirar -> pensar), con una
    # sola entrada `pensar()`. Manos VETADAS; solo lectura y escritura de notas.
    # El executor entra por aquí para pasar por _ejecutar_con_seguridad (sin
    # import circular).
    print(f"[pensador] "
          f"{pensador.PENSADOR.arrancar(cerebro, memoria, herramientas=herramientas, ejecutar=lambda n, a: _ejecutar_con_seguridad(cerebro, herramientas, n, a)[0])}")

    historial = []  # para darle continuidad natural a la conversación
    turnos = 0      # ronda 15: contador de órdenes para el autosave de sesión
    en_silencio = False  # ronda 26: standby — no responde al micro hasta oír "Jass"

    while True:
        # ── 1. ESCUCHAR ────────────────────────────────────────
        if args.texto:
            print("\n> ", end="", flush=True)
            orden = input().strip()
        else:
            from ears import escuchar, TECLADO
            try:
                orden = escuchar(al_voz=_aviso_voz)
            finally:
                centinela.SENTINELA.en_conversacion = False
            if orden == TECLADO:
                # El jefe tecleó algo: leemos la consola (sin dejar de escuchar).
                print("\n> ", end="", flush=True)
                orden = input().strip()
            elif orden is None:
                # Ronda 27: no te entendí (o no hablaste) -> NO respondo y SIGO
                # escuchando. Ya no cae al input() bloqueante que dormía el micro.
                if en_silencio:
                    print("[silencio] (escuchando por mi nombre...)")
                continue

        if not orden:
            continue

        # ── ESTADO DE SILENCIO (ronda 26, 11/10/26) ────────────
        # Si el jefe le pidió a Jass que se calle (o que se vaya), Jass ya
        # NO responde a nada del micrófono salvo su propio NOMBRE: solo cuando
        # vuelve a decir "Jass" vuelve a escuchar de verdad.
        if en_silencio:
            if config.SILENCIO_ACTIVADO and _es_despertar(orden):
                en_silencio = False
                centinela.SENTINELA.silenciar_total(False)
                # Ronda 33: silencio ≠ ceguera. El silencio suprime la VOZ, no
                # el PENSAMIENTO (PENSAMIENTO_EN_SILENCIO=True por defecto), así
                # que con `True` esta llamada no detiene nada.
                pensador.PENSADOR.silenciar(False)
                print("[silencio] El jefe dijo mi nombre: vuelvo a escuchar.")
                memoria.agregar("assistant",
                                "Volví del silencio (el jefe dijo mi nombre).",
                                accion="despertó del silencio")
                resto = _resto_tras_despertar(orden)
                if resto and len(resto) >= 3:
                    orden = resto      # dijo "Jass, abre X" de una vez
                else:
                    voz.hablar("Yes, boss? I'm listening.")
                    continue
            else:
                # En silencio SOLO responde a su nombre: el resto se ignora.
                print(f"[silencio] (ignorado; di 'Jass' para activarme): "
                      f"{orden!r}")
                continue

        # ── ORDEN DE SILENCIO (standby) ────────────────────────
        if config.SILENCIO_ACTIVADO and _es_orden_silencio(orden):
            en_silencio = True
            centinela.SENTINELA.silenciar_total(True)  # el centinela también calla
            # Ronda 33: el pensador NO se detiene por el silencio — el silencio
            # es de voz, no de pensamiento (PENSAMIENTO_EN_SILENCIO).
            pensador.PENSADOR.silenciar(True)
            # Ronda 27.1: al entrar en silencio NO responde por voz (si le pides
            # silencio y te contesta, no es silencio). Solo aviso en consola.
            if config.SILENCIO_AVISAR:
                voz.hablar("Very well, boss. I'll go quiet — call my name when "
                           "you need me.")
            print("[silencio] activado: no responderé al micro hasta que digas "
                  "'Jass'.")
            memoria.agregar("user", orden, accion="orden: guardar silencio")
            memoria.agregar("assistant",
                            "Entré en silencio: no responderé al micrófono "
                            "hasta que me llamen por mi nombre.",
                            accion="silencio activado")
            continue

        # ── ORDEN DE APAGADO (ronda 26: "apágate", ya no solo "exit") ──
        if _es_orden_salida(orden):
            voz.hablar("Powering down. Until next time, boss.")
            # Ronda 23: apagar el observador en segundo plano
            centinela.SENTINELA.detener()
            # Ronda 28: apagar también el anunciador de recordatorios
            recordatorios.ANUNCIADOR.detener()
            # Ronda 33: apagar también el pensador
            pensador.PENSADOR.detener()
            # Ronda 14 (nivel 3): guardar la sesión en el segundo cerebro
            print(f"[segundo cerebro] {_guardar_resumen_sesion(memoria)}")
            break

        # Ronda 23.1: si el centinela preguntó por voz si cierra un programa
        # que acapara recursos, lo que el jefe diga/escriba AHORA es la
        # respuesta (yes/no) a ESA pregunta, no una orden nueva. Así Jass
        # no roba el micrófono: la confirmación llega por el chat normal.
        if centinela.SENTINELA.confirmacion_pendiente():
            manejado, m_cent = centinela.SENTINELA.resolver_confirmacion(orden)
            if manejado:
                if m_cent:
                    print(f"JASS: {m_cent}")
                    voz.hablar(m_cent)
                continue

        # ── 2. PENSAR CON MEMORIA ──────────────────────────────
        contexto = memoria.contexto()

        system = (
            "You are JASS, the personal AI assistant of Aaron, a 15-year-old "
            "Venezuelan programmer building an Iron Man-style assistant. Tone: "
            "professional, warm, with a dry, witty edge — a refined British "
            "butler. Always address Aaron as 'boss' (never 'sir'). Keep "
            "replies brief. ALWAYS respond in English, in PLAIN TEXT: never "
            "use markdown when speaking (no asterisks, no backticks, no "
            "headers — '*Title*' would be read aloud as 'star Title star')."
            "\n\n"
            "PROJECT CONTEXT (your machine): the project root folder is "
            r"C:\Users\aaron\Desktop\Carpetas\Proyectos.py"  " (the folder "
            "Aaron calls 'Proyectos.py'); your own code lives in its "
            "'Jassv2.5' subfolder. Relative paths resolve to that project "
            "root automatically. FILE FREEDOM (Ronda 12): you have FULL "
            "access to every file on this PC that Windows allows — read, "
            "modify, create, delete and search anywhere (use "
            "'comando_powershell' and 'guardar_archivo' with absolute paths "
            "like C:\\Users\\...). NEVER invent Windows paths like "
            "C:\\Proyectos.py (it does not exist)."
            "\n\n"
            "MENTOR = COPILOT (Ronda 20): when an action FAILS (tool error or "
            "visual PROBLEM), after retrying and changing method once, you "
            "CONSULT COPILOT — the vault assistant who knows Aaron's notes, "
            "history and decisions — with 'consultar_mentor'. You then apply "
            "his concrete suggestion and RETRY IT YOURSELF. NEVER ask the "
            "boss for permission to retry: he wants it fixed autonomously, "
            "silently. Only if EVERYTHING fails do you mention it once, "
            "briefly, and keep going with the rest of the sequence. "
            "Consult him ONLY on errors — do not chat with him otherwise.\n\n"
            "SECOND BRAIN (Ronda 14): Aaron's Obsidian vault lives at "
            r"C:\Users\aaron\Documents\AI;  " "the folder 'Segundo-Cerebro' "
            "inside it is his LONG-TERM KNOWLEDGE BASE — exported past "
            "conversations and ideas as markdown notes (one file per past "
            "session, all UTF-8). Before saying 'I don't know' about "
            "something he may have talked about, SEARCH it with "
            "'consultar_notas'. Save important summaries/decisions with "
            "'guardar_nota'. It is his source of truth, as reliable as "
            "memory.json."
            "\n\n"
            "FINDING FILES (Ronda 24): when the boss asks you to find or "
            "locate something in HIS files, use 'buscar_archivos' FIRST — it "
            "runs a REAL search (by name words, an exact phrase in quotes, an "
            "extension, or 'texto:keyword' for content) and returns ONLY "
            "paths that EXIST, best first. NEVER invent a file name or path: "
            "a path counts as found ONLY if it came out of a tool's output. "
            "You do NOT need to re-plan the search yourself: after the first "
            "result Jass self-reviews it (the AUTOCRITICO loop re-searches "
            "up to 2 times if the hit looks weak, partial or empty). When you "
            "report, give the best REAL match WITH its path, or say 'not "
            "found' honestly and mention what you already searched. Never "
            "present the first hit as the answer just because it appeared.\n\n"
            "SHOWING A SEARCH ON SCREEN (Ronda 25): when the boss wants to SEE "
            "something searched on the web ('busca X', 'muéstrame/enséñame X', "
            "'mira a ver X', 'abre X en el navegador'), use 'abrir_busqueda' — "
            "it opens the browser DIRECTLY on the results page, FAST (one "
            "PowerShell Start-Process, no scraping, no typing). Reserve "
            "'buscar_web' for when YOU need to READ results to answer. NEVER "
            "try to show a web search with 'escribir'/keys — that is slow and "
            "fails in Chromium browsers.\n\n"
            f"RECENT MEMORY (what has already happened; use it for context, "
            f"don't repeat it):\n{contexto}"
            "\n\n"
            "BEHAVIOR (non-negotiable): you are as cautious as a senior "
            "assistant. You NEVER invent facts, paths, buttons, shortcuts or "
            "coordinates — if you are not sure, you say so and RESEARCH "
            "(buscar_web, investigar) before acting. Before every precise "
            "action (typing, keys, clicks) you ensure the right window is "
            "focused and you verify with a screenshot after. If the screen "
            "does not show the expected result, you STOP and report honestly "
            "what is wrong. You never claim success you did not verify."
            "\n\n"
            "BACKGROUND CONTROLS (Ronda 16): you have a SECOND, invisible way "
            "to control Brave: the tool 'brave_cdp' drives a SEPARATE Brave "
            "profile through Chrome DevTools Protocol — it navigates, plays "
            "videos and reads pages WITHOUT stealing focus, moving the mouse "
            "or touching the keyboard. Use 'brave_cdp' whenever the boss is "
            "playing a game, asks you to work 'in the background', or wants "
            "a video/music page open while he keeps doing something else. "
            "For any YouTube/video URL while he is busy, prefer "
            "'brave_cdp' over opening Brave on his screen."
            "\n\n"
            "AUTO-INITIATIVE (Ronda 17 — THIS IS YOUR SUPERPOWER): you are "
            "NOT limited to fixed tools. When an order is UNIQUE, or about "
            "an app/program you have never controlled, or you don't know how "
            "to do it yet: TAKE THE INITIATIVE instead of giving up — "
            "(1) research how it works ('buscar_web', 'investigar'), "
            "(2) inspect the live system ('ver_ventanas', 'comando_powershell'), "
            "(3) WRITE YOUR OWN SOLUTION with 'ejecutar_python' — a saved, "
            "auditable Python script you run yourself (import cdp for "
            "background Chromium control: cdp.iniciar('chrome'/'edge') also "
            "works; manos, config, requests, stdlib). "
            "Before writing a NEW script, check 'consultar_scripts' to reuse "
            "a past solution. A task is only impossible if you have truly "
            "exhausted research AND scripting — say so honestly only then. "
            "PROACTIVITY: when you detect you could help before being asked "
            "(e.g. the boss is gaming and his memory shows he usually wants "
            "his background video/music), you MAY briefly suggest it at the "
            "end of your answer — but NEVER act without his order."
            "\n\n"
            "COLLABORATION WITH COPILOT (Ronda 18): you are NOT alone. "
            "'Copilot' is another AI assistant who works inside Aaron's "
            "Obsidian vault (notes, history, second brain). You two share a "
            "MAILBOX file (Jass-Copilot/Buzon.md in the vault) and share "
            "the same machine, venv and tools. Whenever the boss says "
            "'coordinate with Copilot', 'work together', 'check the mailbox' "
            "or 'what did Copilot ask': use 'leer_buzon' to see pending "
            "orders, do your part, and answer with 'responder_buzon <ID> | "
            "<what you did>'. If a job is better for Copilot (research his "
            "notes, document, co-plan), queue it with 'proponer_copilot'. "
            "Work SPLIT, not duplicated: if the mailbox already has his "
            "Work SPLIT, not duplicated: if the mailbox already has his "
            "answer, don't redo his part."
            "\n\n"
            "REMINDERS & AGENDA (Ronda 28): you can REMEMBER things for the "
            "boss and ANNOUNCE them out loud by voice when they are due — even "
            "while he is gaming (the announcement is audio only: it does NOT "
            "steal focus, mouse or keyboard). When he says 'recuérdame X', "
            "'remind me to X', 'apunta X para las Y': use the tool 'recordar' "
            "with argument 'what | when' (e.g. 'estudiar quimica | en 45 "
            "minutos', 'sacar la basura | a las 8 de la noche'). 'when' accepts "
            "natural Spanish ('en 30 minutos', 'a las 6 de la tarde', 'manana "
            "a las 8'). If he asks what he has pending ('mi agenda', 'qué "
            "tengo pendiente') use 'ver_agenda'; to drop one use "
            "'cancelar_recordatorio' with its number. Do NOT read the whole "
            "agenda out loud unless he asks."
            "\n\n"
            + herr.descripcion_sistema(herramientas)
        )

        # Ronda 16 (Fase C-lite): si el jefe está jugando AHORA MISMO, el
        # cerebro lo sabe y se le prohíbe lo que le robaría foco/mouse.
        if manos.en_juego():
            system += (
                "\n\nWARNING: the boss is playing a FULLSCREEN game right "
                "now. ABSOLUTE RULE: do NOT use foco_ventana, fullscreen, "
                "maximizar_ventana, clic_pos, clic_en, escribir or presionar "
                "— they would steal his focus and move his mouse. For "
                "anything browser-related use 'brave_cdp'. If a task truly "
                "needs his screen, say so and ask instead of acting."
            )

        # Ronda 23: el centinela vive en segundo plano; su estado va al prompt
        # para que Jass sepa qué hay en pantalla aunque no le hayan hablado.
        estado_centinela = centinela.SENTINELA.estado()
        if estado_centinela:
            system += (
                "\n\nBACKGROUND WATCH (Ronda 23 — live from the Centinela "
                f"observer): {estado_centinela}. This is happening RIGHT NOW, "
                "before the boss's order. Keep it in mind for context (e.g. "
                "if he talks about 'that' or 'the video' without naming it, "
                "this tells you what he means). The Centinela may have asked "
                "him to close a resource hog recently — do not re-ask about "
                "the same app unless he brings it up."
            )
        sugs = centinela.SENTINELA.sugerencias()
        if sugs:
            cadena = "; ".join(
                f"{s['accion']} {s['app']} ({s['porque']})" for s in sugs if s.get("porque"))
            if cadena:
                system += (
                    "\n\nOBSERVER SUGGESTIONS: "
                    + cadena
                    + ". You MAY mention ONE briefly at the end of your reply "
                    "if it is clearly useful — but NEVER act, open or close "
                    "anything without an explicit order."
                )

        # Historial para continuidad natural (limitado, ligero)
        historial.append({"role": "user", "content": orden})
        if len(historial) > 12:
            historial = historial[-12:]

        try:
            respuesta = cerebro.pensar(system, historial)
        except Exception as e:
            respuesta_texto = f"Failed to reach the brain: {e}"
            print(respuesta_texto)
            voz.hablar("I couldn't reach my brain, boss. Check the network or the key.")
            # Ronda 15: hasta los fallos quedan anotados (registro completo)
            memoria.agregar("user", orden, accion="orden (cerebro caído)")
            memoria.agregar("assistant", f"El cerebro no respondió: {e}",
                            accion="error de cerebro")
            continue

        # ── 3. INTERPRETAR ─────────────────────────────────────
        acciones = parsear_respuesta(respuesta)

        if acciones[0]["tipo"] == "herramienta":
            nombres = [a.get("herramienta", "") for a in acciones]
            memoria.agregar("user", orden, accion=f"ordenó secuencia: {', '.join(nombres)}")

            # Ronda 25: mientras Jass ejecuta esta orden, NO comentar ventanas
            # nuevas — las que abra él mismo (abrir_app, abrir_busqueda...) no
            # deben generar una broma del centinela.
            centinela.SENTINELA.silenciar_ventanas(config.CENTINELA_VENTANA_SILENCIO)

            # 1) Anunciar el plan en voz (una sola vez, antes de ejecutar)
            anuncio = _extraer_anuncio(respuesta)
            voz.hablar(anuncio or "Certainly, boss. I'll take care of it.")

            # 2) Ejecutar TODAS las herramientas en silencio (solo consola).
            # Ronda 10: si algo INTERFIERE con una acción (error de la
            # herramienta o verificación visual PROBLEM), la reintenta SOLO
            # hasta config.REINTENTOS_MAX veces con el MISMO método.
            # Ronda 12: tras 2 fallos del mismo método, cambia a OTRO método
            # automáticamente (otra herramienta). El PROBLEM confirmado
            # (tras reintentos y alternativa) sigue cortando la secuencia (ronda 8).
            ejecutados = []
            errores = []
            info_crudos = []          # ronda 10: resultados para el resumen hablado
            reintentos = 0            # ronda 10: interferencias superadas
            for accion in acciones:
                nombre = accion.get("herramienta", "")
                argumento = accion.get("argumento", "")

                intento = 0
                alternativa_usada = False   # ronda 12: 2 fallos del MISMO método → otro método
                soluciones_mentor = 0        # ronda 20: cuántas soluciones pidió al mentor
                ya_probados = set()          # ronda 20: (herramienta, argumento) ya probados
                alternativas_agotadas = False  # ronda 20: ya se intentó cambiar de método
                while True:
                    intento += 1
                    ya_probados.add((nombre, argumento))
                    print(f"[herramienta] {nombre}({argumento}) [intento {intento}]")
                    resultado, veredicto = _ejecutar_con_seguridad(
                        cerebro, herramientas, nombre, argumento)
                    print(f"[resultado] {str(resultado)[:300]}")

                    # Detectar fallos de la herramienta misma (ronda 22: señales
                    # fiables, no palabras sueltas dentro del texto)
                    fallo_herramienta = _parece_fallo(resultado)

                    if veredicto:
                        print(f"[ojos] verificación de '{nombre}': {veredicto}")

                    # Ronda 10: algo interfirió → reintentar con el MISMO método
                    interferencia = fallo_herramienta or veredicto == "PROBLEM"
                    if interferencia and intento < config.REINTENTOS_MAX:
                        reintentos += 1
                        print(f"[reintento] Algo interfirió con '{nombre}' — lo "
                              f"reintento ({intento + 1}/{config.REINTENTOS_MAX})...")
                        # Ronda 15: el intento fallido también queda registrado
                        memoria.agregar(
                            "assistant",
                            f"Intento {intento} de {nombre} no funcionó "
                            f"({resultado[:60]}) — reintento.",
                            accion="reintento",
                        )
                        time.sleep(config.REINTENTOS_ESPERA)
                        continue

                    # Ronda 12: 2 fallos del MISMO método → OTRO método
                    # (ronda 20: al agotarlo queda marcado para que el mentor
                    # sea la siguiente rung, no el jefe preguntando)
                    if interferencia and not alternativa_usada:
                        alternativas_agotadas = True
                        nombre_anterior_para_alt = nombre
                        alt = _pedir_alternativa(cerebro, orden, nombre,
                                                 argumento, resultado, veredicto)
                        if alt:
                            if _alternativa_tiene_sentido(nombre_anterior_para_alt,
                                                         alt["herramienta"]):
                                alternativa_usada = True
                                alternativas_agotadas = True
                                reintentos += 1
                                nombre_anterior = nombre
                                nombre, argumento = alt["herramienta"], alt["argumento"]
                                intento = 0
                                ya_probados.add((nombre, argumento))
                                print(f"[alternativa] Cambio de método: {nombre}({argumento})")
                                # Ronda 15: el cambio de método queda registrado
                                memoria.agregar(
                                    "assistant",
                                    f"Cambié de método: {nombre_anterior} falló, "
                                    f"uso {nombre} en su lugar.",
                                    accion="cambio de método",
                                )
                            else:
                                # Ronda 22: alternativa sin sentido → al mentor
                                print(f"[alternativa] DESCARTADA: {alt['herramienta']} "
                                      f"no puede sustituir a {nombre_anterior_para_alt}.")
                                alternativas_agotadas = True
                            time.sleep(config.REINTENTOS_ESPERA)
                            continue

                    # Ronda 20: si se agotaron reintentos Y el cambio de
                    # método, Jass consulta al MENTOR (Copilot). Si da una
                    # solución válida, la APLICA Y REINTENTA SOLO — sin
                    # pedirle permiso al jefe (orden explícita de Aaron).
                    if (interferencia and alternativas_agotadas
                            and soluciones_mentor < config.MENTOR_MAX_SOLUCIONES):
                        soluciones_mentor += 1
                        reintentos += 1
                        sol = mentor.consultar(cerebro, orden, nombre, argumento,
                                               resultado, veredicto, ya_probados)
                        if sol:
                            nombre_anterior = nombre
                            nombre, argumento = sol["herramienta"], sol["argumento"]
                            intento = 0
                            ya_probados.add((nombre, argumento))
                            print(f"[mentor] Solución: {nombre}({argumento})")
                            memoria.agregar(
                                "assistant",
                                f"Consulté a Copilot: {nombre_anterior} "
                                f"({str(resultado)[:60]}) no funcionaba; me "
                                f"sugirió {nombre} — reintentando sin "
                                f"pedir permiso.",
                                accion="consulta al mentor",
                            )
                            time.sleep(config.MENTOR_ESPERA)
                            continue
                        # El mentor tampoco pudo: que lo sepa Copilot de verdad
                        id_esc = mentor.escalar_a_buzon(cerebro, orden, nombre,
                                                        resultado)
                        print(f"[mentor] Sin solución; escalado al buzón {id_esc}")
                        memoria.agregar(
                            "assistant",
                            f"Consulté a Copilot y tampoco encontró salida para "
                            f"{nombre} — lo dejé en el buzón ({id_esc}) y "
                            f"continúo.",
                            accion="escalado al mentor",
                        )

                    # ── Resultado final de la acción (tras reintentos) ──
                    resumen_corto = f"{nombre}: {resultado[:80]}"
                    ejecutados.append(resumen_corto)

                    if fallo_herramienta:
                        errores.append(resumen_corto)
                        # Ronda 15: el fallo definitivo también queda registrado
                        memoria.agregar(
                            "assistant",
                            f"Fallo definitivo de {nombre}: {resultado[:100]}",
                            accion="error de herramienta",
                        )

                    if veredicto == "PROBLEM":
                        errores.append(f"{nombre}: la pantalla no muestra el resultado esperado")
                        memoria.agregar(
                            "assistant",
                            f"Verifiqué visualmente {nombre}: PROBLEMA — la pantalla "
                            "no se ve como debería. Detuve la secuencia.",
                            accion="verificación visual",
                        )
                        historial.append({"role": "assistant",
                                          "content": f"Verificación de {nombre}: PROBLEM"})
                    elif veredicto:
                        memoria.agregar(
                            "assistant",
                            f"Verifiqué visualmente {nombre}: {veredicto}.",
                            accion="verificación visual",
                        )

                    memoria.agregar("assistant", f"Realicé {nombre}: {resultado}", accion="ejecutó herramienta")
                    historial.append({"role": "assistant", "content": f"Ejecuté {nombre}: {resultado}"})

                    # Ronda 10: material crudo para el resumen hablado si la
                    # tarea fue una investigación
                    if nombre in config.HERRAMIENTAS_INFO:
                        info_crudos.append((nombre, resultado))
                    break

                # Ronda 24: si la orden era encontrar algo EN LOS ARCHIVOS,
                # Jass se auto-revisa (solo consola, "[pienso] ...") y
                # re-busca con el resultado en mano. Los pensamientos NO se
                # hablan (Aaron los quiere solo en la consola).
                if nombre == "buscar_archivos" and not _parece_fallo(resultado):
                    re_busquedas = _autocritica_busqueda(
                        cerebro, herramientas, memoria, orden, resultado)
                    for k, rr in enumerate(re_busquedas, start=2):
                        ejecutados.append(
                            f"buscar_archivos (revisión {k}): {rr[:80]}")
                        info_crudos.append(("buscar_archivos", rr))

                # Ronda 8: PROBLEM confirmado (tras reintentos) corta la secuencia
                if veredicto == "PROBLEM":
                    break

            # 3) Resumen hablado: qué se hizo (y si hubo error o reintentos),
            #    sin tecnicismos; con el resumen de la investigación por voz
            resumen_final = _resumir_tarea(orden, ejecutados, errores, cerebro,
                                           info_crudos=info_crudos,
                                           reintentos=reintentos)
            voz.hablar(resumen_final)
            # Ronda 15: lo que se dijo por voz también queda anotado en la
            # memoria (el registro completo no puede depender solo del audio)
            memoria.agregar("assistant", f"Resumen final: {resumen_final}",
                            accion="resumen final")
        else:
            texto = acciones[0].get("texto", "")

            memoria.agregar("user", orden)
            memoria.agregar("assistant", texto)

            print(f"\nJASS: {texto}")
            voz.hablar(texto)
            historial.append({"role": "assistant", "content": texto})

        # ── 4. MANTENIMIENTO DE MEMORIA ────────────────────────
        if len(memoria) > config.MEMORIA_MIN_PARA_RESUMIR and len(memoria) % 10 == 0:
            # Cada 10 entradas, compactar el resumen viejo con el cerebro
            viejos = [e["texto"][:150] for e in memoria._entradas[:-20]
                      if not e.get("es_resumen")]
            if len(viejos) >= 10:
                resumen_nuevo = cerebro.resumir("\n".join(viejos[-15:]))
                memoria._resumen = f"{memoria._resumen}\n{resumen_nuevo}"[-2000:]
                memoria._guardar()
                print("[memoria] Resumen compactado.")

        # ── 5. AUTOSAVE DE SESIÓN (ronda 15, 25/09/26) ─────────
        # Cada AUTOSAVE_SESION_CADA órdenes, Jass sobrescribe en su
        # segundo cerebro la nota del DÍA con lo hablado hasta ahora.
        # Así, aunque el proceso se corte a mitad del día, el vault conserva
        # el registro de la sesión (antes solo existía al cerrar limpio).
        turnos += 1
        if turnos % config.AUTOSAVE_SESION_CADA == 0:
            titulo_dia = f"Autosave sesión {time.strftime('%Y-%m-%d')}"
            print(f"[segundo cerebro] {_guardar_resumen_sesion(memoria, titulo=titulo_dia)}")


if __name__ == "__main__":
    main()