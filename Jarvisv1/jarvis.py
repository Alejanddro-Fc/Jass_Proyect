# jarvis.py - El bucle principal de Jarvis v1
# Cómo piensa (este es el "mejora" respecto a tu loop anterior):
#   1. Escucha (voz o texto)
#   2. INYECTA LA MEMORIA en el system prompt (¡aquí estaba tu bug!)
#   3. El cerebro decide: usar una herramienta (JSON) o responder (texto)
#   4. Ejecuta la herramienta y cuenta el resultado
#   5. Guarda TODO en la memoria (con dedup y límite)
#   6. Habla la respuesta
#
# Usa:  python jarvis.py            (modo voz)
#       python jarvis.py --texto    (solo teclado)

import argparse
import json
import sys
import time
import re

import config
import memoria as mem
import cerebro as cer
import herramientas as herr
import manos
import ojos
import voz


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


def _frase_intentos(reintentos: int) -> str:
    """Ronda 10: frase corta que dice cuántos intentos extra necesitó Jarvis.
    Vacía si no hubo interferencias (todo salió al primer intento)."""
    if reintentos <= 0:
        return ""
    if reintentos == 1:
        return " It took me one extra attempt, sir, but I got there."
    return f" It took me {reintentos} extra attempts, sir, but I got there."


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
            return (f"Sir, I must report a problem. I tried {veces} "
                    f"time{'s' if veces > 1 else ''} to complete "
                    f"{' '.join(ejecutados)[:150] or 'your request'}, "
                    f"but something went wrong with: {fallos}. I stopped "
                    "before making it worse. Would you like me to try again?")
        return (f"Sir, I must report a problem. I attempted {' '.join(ejecutados)[:200] or 'carry out your request'}, "
                f"but something went wrong with: {fallos}. I stopped before "
                "making it worse. Would you like me to try again?")
    lista = "\n".join(f"- {e}" for e in ejecutados) if ejecutados else "- (nothing ran)"

    # Ronda 10: investigación → el resumen hablado cuenta LO ENCONTRADO
    if info_crudos:
        crudos = "\n\n".join(f"[{n}]\n{r[:800]}" for n, r in info_crudos)
        system = (
            "You are JARVIS, the personal AI assistant of Aaron. Reply in "
            "English with TWO or THREE short sentences that you will say "
            "out loud. Summarize the KEY FACTS of this research in natural "
            "language (weather, news, data, results...) as a refined British "
            "butler would. No tool names, no raw links, no commands, no "
            "technical details."
        )
        user = f"Aaron asked: {orden}\n\nWhat the research found:\n{crudos[:3500]}"
        try:
            r = cerebro.pensar(system, [{"role": "user", "content": user}])
            r = str(r).strip().strip('"')
            if r:
                return r[:400] + _frase_intentos(reintentos)
        except Exception:
            pass
        base = ("Sir, I completed the research. The key findings are: "
                + crudos[:200].replace("\n", " "))
        return base[:400] + _frase_intentos(reintentos)

    # Tarea normal terminada sin errores
    system = (
        "You are JARVIS, the personal AI assistant of Aaron. Reply in English "
        "with ONE or TWO short sentences that you will say out loud. Announce "
        "that the task is FINISHED, describe briefly WHAT was accomplished for "
        "the user in natural terms (no file paths, no command names, no "
        "internal details). Tone: refined British butler."
    )
    user = f"Aaron's order: {orden}\nWhat I executed:\n{lista}"
    try:
        r = cerebro.pensar(system, [{"role": "user", "content": user}])
        r = str(r).strip().strip('"')
        return (r[:300] if r else "Done, sir. I finished your request.") + _frase_intentos(reintentos)
    except Exception:
        pass
    return "Done, sir. I finished your request as you asked." + _frase_intentos(reintentos)


def ejecutar_herramienta(herramientas: dict, nombre: str, argumento: str) -> str:
    if nombre not in herramientas:
        return f"Herramienta desconocida: {nombre}"
    _, fn = herramientas[nombre]
    try:
        return str(fn(argumento))
    except Exception as e:
        return f"Error al ejecutar {nombre}: {e}"


def _verificar_paso(cerebro, nombre: str, argumento: str, resultado: str) -> str | None:
    """
    Ronda 8: tras CADA acción, Jarvis se 'mira la pantalla' — captura y le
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
    parser = argparse.ArgumentParser(description="Jarvis v1")
    parser.add_argument("--texto", action="store_true", help="Modo solo teclado")
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print("=" * 50)
    print("   J A R V I S   v1   -  mode", "KEYBOARD" if args.texto else "VOICE + KEYBOARD")
    print("   Type 'exit' to quit.")
    print("=" * 50)

    # ── Arranque de módulos ────────────────────────────────────
    memoria = mem.Memoria()
    cerebro = cer.Cerebro()
    herr.CEREBRO = cerebro                  # conecta el cerebro a ver_pantalla
    herramientas = herr.construir_herramientas()

    voz.hablar("Good evening, sir. Jarvis online.", sincrono=True)

    historial = []  # para darle continuidad natural a la conversación

    while True:
        # ── 1. ESCUCHAR ────────────────────────────────────────
        if args.texto:
            print("\n> ", end="", flush=True)
            orden = input().strip()
        else:
            from oidos import escuchar
            orden = escuchar()
            if orden is None:
                # Fallback a teclado en esa iteración
                print("\n> ", end="", flush=True)
                orden = input().strip()

        if not orden:
            continue
        if orden.lower() in ("salir", "exit", "quit", "termina"):
            voz.hablar("Until next time, sir.")
            break

        # ── 2. PENSAR CON MEMORIA ──────────────────────────────
        contexto = memoria.contexto()

        system = (
            "You are JARVIS, the personal AI assistant of Aaron, a 15-year-old "
            "Venezuelan programmer building an Iron Man-style assistant. Tone: "
            "professional, warm, with a dry, witty edge — a refined British "
            "butler. Keep replies brief. ALWAYS respond in English."
            "\n\n"
            "PROJECT CONTEXT (your machine): the project root folder is "
            r"C:\Users\aaron\Desktop\Carpetas\Proyectos.py"  " (the folder "
            "Aaron calls 'Proyectos.py'); your own code lives in its "
            "'Jarvisv1' subfolder. When Aaron asks for something 'in the "
            "Proyectos.py folder', save it there using RELATIVE paths (they "
            "resolve to the project root automatically). NEVER invent Windows "
            "paths like C:\\Proyectos.py (it does not exist) and NEVER "
            "recursively scan a whole drive."
            "\n\n"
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
            + herr.descripcion_sistema(herramientas)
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
            voz.hablar("I couldn't reach my brain, sir. Check the network or the key.")
            continue

        # ── 3. INTERPRETAR ─────────────────────────────────────
        acciones = parsear_respuesta(respuesta)

        if acciones[0]["tipo"] == "herramienta":
            nombres = [a.get("herramienta", "") for a in acciones]
            memoria.agregar("user", orden, accion=f"ordenó secuencia: {', '.join(nombres)}")

            # 1) Anunciar el plan en voz (una sola vez, antes de ejecutar)
            anuncio = _extraer_anuncio(respuesta)
            voz.hablar(
                anuncio
                or f"Certainly, sir. I will do as you ask: {orden[:120]}. "
                   "I will report back when it is done."
            )

            # 2) Ejecutar TODAS las herramientas en silencio (solo consola).
            # Ronda 10: si algo INTERFIERE con una acción (error de la
            # herramienta o verificación visual PROBLEM), la reintenta SOLO
            # hasta config.REINTENTOS_MAX veces; el total de interferencias
            # superadas se dice en el resumen final. El PROBLEM confirmado
            # (tras reintentos) sigue cortando la secuencia (ronda 8).
            ejecutados = []
            errores = []
            info_crudos = []          # ronda 10: resultados para el resumen hablado
            reintentos = 0            # ronda 10: interferencias superadas
            for accion in acciones:
                nombre = accion.get("herramienta", "")
                argumento = accion.get("argumento", "")

                intento = 0
                while True:
                    intento += 1
                    print(f"[herramienta] {nombre}({argumento}) [intento {intento}]")
                    resultado = ejecutar_herramienta(herramientas, nombre, argumento)
                    print(f"[resultado] {resultado}")

                    # Detectar fallos de la herramienta misma
                    bajo = resultado.lower()
                    fallo_herramienta = any(k in bajo for k in (
                        "error", "timed out", "couldn't", "fail", "unknown",
                        "no puedo", "no encontrado",
                    ))

                    # Ojos: verificar que el efecto realmente se ve en pantalla
                    veredicto = _verificar_paso(cerebro, nombre, argumento, resultado)
                    if veredicto:
                        print(f"[ojos] verificación de '{nombre}': {veredicto}")

                    # Ronda 10: algo interfirió → reintentar solo
                    interferencia = fallo_herramienta or veredicto == "PROBLEM"
                    if interferencia and intento < config.REINTENTOS_MAX:
                        reintentos += 1
                        print(f"[reintento] Algo interfirió con '{nombre}' — lo "
                              f"reintento ({intento + 1}/{config.REINTENTOS_MAX})...")
                        time.sleep(config.REINTENTOS_ESPERA)
                        continue

                    # ── Resultado final de la acción (tras reintentos) ──
                    resumen_corto = f"{nombre}: {resultado[:80]}"
                    ejecutados.append(resumen_corto)

                    if fallo_herramienta:
                        errores.append(resumen_corto)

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

                # Ronda 8: PROBLEM confirmado (tras reintentos) corta la secuencia
                if veredicto == "PROBLEM":
                    break

            # 3) Resumen hablado: qué se hizo (y si hubo error o reintentos),
            #    sin tecnicismos; con el resumen de la investigación por voz
            voz.hablar(_resumir_tarea(orden, ejecutados, errores, cerebro,
                                      info_crudos=info_crudos,
                                      reintentos=reintentos))
        else:
            texto = acciones[0].get("texto", "")

            memoria.agregar("user", orden)
            memoria.agregar("assistant", texto)

            print(f"\nJARVIS: {texto}")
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


if __name__ == "__main__":
    main()