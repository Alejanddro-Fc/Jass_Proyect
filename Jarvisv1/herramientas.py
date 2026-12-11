# herramientas.py - Catálogo de herramientas de Jarvis v1
# El cerebro NO ejecuta código: solo elige una herramienta de esta lista
# y Jarvis la ejecuta. Misma arquitectura que el OpenCode que te atiende.

import re
import time

import funciones
import manos
import ojos


def _ver_pantalla(cerebro, pregunta: str) -> str:
    """Envuelve ojos.ver_pantalla con el cerebro real (se inyecta al arrancar)."""
    return ojos.ver_pantalla(cerebro, pregunta)


def _esperar(segundos: str) -> str:
    """Pauses N seconds (for sequences like: open X, wait, close X)."""
    try:
        n = float(str(segundos).replace(",", ".").strip())
    except ValueError:
        n = 3.0
    n = max(0.5, min(n, 30))     # safety cap: 30 s maximum
    time.sleep(n)
    return f"Waited {n:.0f} seconds."


def _clic_en(cerebro, descripcion: str) -> str:
    """
    CLIC POR VISIÓN (ronda 9): localiza un elemento EN PANTALLA por su
    descripción (ej: 'the search box of the calculator') antes de hacer clic.
    Nunca adivina coordenadas: la visión las encuentra, o responde NO_VISIBLE
    y no se clica nada.
    """
    if cerebro is None:
        return "Brain not connected yet."
    descripcion = str(descripcion).strip()
    if not descripcion:
        return "Format error: describe the element to click (e.g. 'the play button')."
    try:
        b64 = ojos.capturar()
    except Exception as e:
        return f"Couldn't capture screen: {e}"
    pregunta = (
        f"Look at the screen. Find THIS element: '{descripcion}'. "
        "Answer EXACTLY with its coordinates 'x,y' (top-left is 0,0; the "
        "image is 800px wide). If the element is NOT visible on screen, "
        "answer exactly 'NO_VISIBLE'. NEVER invent coordinates."
    )
    try:
        r = (cerebro.ver(pregunta, b64) or "").strip()
    except Exception as e:
        return f"Vision failed: {e}"
    m = re.search(r"(\d{1,4})\s*[,;]\s*(\d{1,4})", r)
    if not m:
        return (f"'{descripcion}' not located on screen (vision said: "
                f"{r[:60]}). Try foco_ventana or scroll first, or press "
                "the right shortcut instead.")
    x_img, y_img = int(m.group(1)), int(m.group(2))
    factor = ojos.escala_monitor()
    x_nat, y_nat = int(x_img * factor), int(y_img * factor)
    return manos.clic_pos(f"{x_nat},{y_nat}")


# El cerebro se registra aquí cuando jarvis.py arranca (evita import circular).
CEREBRO = None


def construir_herramientas():
    """Devuelve el diccionario de herramientas con el cerebro ya conectado."""
    return {
        "abrir_app": (
            "Open an application. Argument: the app key name OR its real name "
            "(spotify, brave, chrome, discord, roblox, stardew, notepad, "
            "calculadora, archivos, prism, obsidian, vscode...). Unknown names "
            "are searched automatically in Start Menu, registry and Store.",
            manos.abrir_app,
        ),
        "cerrar_app": (
            "Close an application. Argument: same name as abrir_app.",
            manos.cerrar_app,
        ),
        "foco_ventana": (
            "Bring an open app's window to the FRONT (activate it). Use this "
            "BEFORE typing or pressing keys when the app might not be focused. "
            "Argument: the app name.",
            manos.foco_ventana,
        ),
        "maximizar_ventana": (
            "Maximize an app's window (fills the screen but keeps the title "
            "bar). Argument: the app name.",
            manos.maximizar_ventana,
        ),
        "fullscreen": (
            "REAL fullscreen: focus the app window and press F11 to enter "
            "true fullscreen mode. Use this INSTEAD of pressing 'win+up' "
            "(which only maximizes). Argument: the app name (e.g. 'brave').",
            manos.fullscreen,
        ),
        "escribir": (
            "Type text into the focused window (as if the user were typing). "
            "Argument: the text to type. To search music/apps, the search box "
            "must be focused first: press 'ctrl+l' (or 'ctrl+f') BEFORE typing "
            "if the app doesn't show a focused search field "
            "(e.g. Spotify in fullscreen).",
            manos.escribir,
        ),
        "presionar": (
            "Press key(s). Argument: 'enter', 'escape', 'win+d', 'ctrl+s', "
            "'ctrl+l' (focus search box), etc.",
            manos.presionar,
        ),
        "comando_powershell": (
            "Run a real PowerShell command on the system. Use RELATIVE paths "
            "(they resolve to the project root 'Proyectos.py' automatically) "
            "or full paths. To create a text file prefer the tool "
            "'guardar_archivo'. NEVER scan a whole drive recursively "
            "(e.g. 'Get-ChildItem -Path C:\\ -Recurse' times out). "
            "Argument: the exact command.",
            manos.comando_powershell,
        ),
        "guardar_archivo": (
            "Create or save a text file with content (UTF-8). Use this for "
            "writing notes, summaries or any file. "
            "Argument format: 'file_name.txt | content here'. Relative file "
            "names are saved in the project root folder (Proyectos.py).",
            manos.guardar_archivo,
        ),
        "ver_pantalla": (
            "Take a screenshot and ANALYZE it with AI to answer what is asked "
            "about what is visible. Argument: the question "
            "(e.g. 'what is on screen right now?').",
            lambda pregunta: _ver_pantalla(CEREBRO, pregunta),
        ),
        "clic_en": (
            "CLICK BY VISION: find an element on screen by description "
            "(e.g. 'the Search box of Spotify', 'the green Play button') and "
            "click it. Use this INSTEAD of guessing coordinates or raw clicks. "
            "Argument: the element description. It refuses to click if the "
            "element is not visible.",
            lambda desc: _clic_en(CEREBRO, desc),
        ),
        "clic_pos": (
            "Click the mouse at exact coordinates of the NATIVE screen. "
            "Argument: 'x,y'. Prefer 'clic_en' (by vision) unless you know "
            "the position for sure.",
            manos.clic_pos,
        ),
        "buscar_web": (
            "Search the internet (DuckDuckGo). Use for ANY fact, news, "
            "shortcut, button name or data you are not 100% sure about — "
            "NEVER answer from memory when you can search. "
            "Argument: the search query.",
            funciones.buscar_web,
        ),
        "leer_url": (
            "Open a web page and return its content as readable text. "
            "Argument: the full URL (https://...).",
            funciones.leer_url,
        ),
        "youtube_transcript": (
            "Get the transcript/closed captions of a YouTube video. "
            "Argument: the YouTube URL.",
            funciones.youtube_transcript,
        ),
        "leer_x": (
            "Read a tweet/post from X (Twitter) and return its text. "
            "Argument: the tweet URL (x.com/.../status/...).",
            funciones.leer_x,
        ),
        "leer_pdf": (
            "Extract the text of a local PDF file. Argument: the file path.",
            funciones.leer_pdf,
        ),
        "cageero_live": (
            "Real-time status of the streamer CAGeero on Kick (live? title? "
            "viewers?). Argument: anything, e.g. 'now'.",
            lambda _x: funciones.cageero_live(),
        ),
        "investigar": (
            "RESEARCH a topic: search the web, open the best 3 sources and "
            "return the raw evidence. Use when you must find out HOW to do "
            "something (a shortcut, a button, an API) before acting. "
            "Argument: the topic.",
            funciones.investigar,
        ),
        "esperar": (
            "Pause N seconds before the next action. Use it when the order says "
            "'wait', 'after a few seconds', 'then'. "
            "Argument: number of seconds (e.g. '5').",
            _esperar,
        ),
    }


def descripcion_sistema(herramientas: dict) -> str:
    """Genera la descripción de herramientas para el system prompt del cerebro."""
    lineas = ["AVAILABLE TOOLS:"]
    for nombre, (desc, _fn) in herramientas.items():
        lineas.append(f"- {nombre}: {desc}")
    lineas.append(
        "RULES: If the user asks for something a tool can do, your reply has "
        "TWO parts in this order: "
        "(1) FIRST, exactly one spoken line starting with 'PLAN: ' — a short "
        "announcement of WHAT you will do for the user and that you will "
        "report when it is done (e.g. 'PLAN: Certainly, sir. I will create a "
        "text file about stoic philosophy and I will let you know when it is "
        "finished.'). Do not include technical details (no paths, no commands). "
        "(2) THEN one JSON per tool action, one per line: "
        '{"herramienta": "tool_name", "argumento": "..."}  (no extra text '
        "after the JSONs). "
        "SEQUENCES: If the user asks for SEVERAL actions in order (e.g. 'open "
        "X and then close it after a few seconds'), return ONE JSON per "
        "action, in the exact requested order. Use the 'esperar' tool between "
        "actions whenever the order implies a pause ('a few seconds', "
        "'wait'). Maximum 8 tools per message. "
        "MUSIC REQUESTS (play an artist/song) — ALWAYS return this exact "
        "FULL sequence, never a single tool: "
        '{"herramienta":"abrir_app","argumento":"spotify"} '
        '{"herramienta":"esperar","argumento":"8"} '
        '{"herramienta":"maximizar_ventana","argumento":"spotify"} '
        '{"herramienta":"foco_ventana","argumento":"spotify"} '
        '{"herramienta":"presionar","argumento":"ctrl+l"} '
        '{"herramienta":"escribir","argumento":"<artist or song name>"} '
        '{"herramienta":"esperar","argumento":"2"} '
        '{"herramienta":"presionar","argumento":"enter"} '
        "(one per line, 8 JSONs). IF the user also asks for FULLSCREEN, "
        "insert the tool 'fullscreen' AFTER 'maximizar_ventana' and THEN "
        "repeat 'foco_ventana' right before 'ctrl+l' (the window must be "
        "foreground again so the keystrokes reach it; both required, in that "
        "order: maximizar_ventana, fullscreen, foco_ventana, ctrl+l, "
        "escribir, enter). The automatic visual check after each "
        "step will confirm it is working. " 
        "AFTER EACH ACTION Jarvis automatically takes a screenshot and checks "
        "the screen: if it detects the action did NOT work (PROBLEM), it "
        "stops the sequence and says what went wrong — you do NOT need to "
        "call 'ver_pantalla' yourself for that. "
        "CAUTION RULES (absorb these like your life depends on it): "
        "(1) NEVER invent: never state a fact, shortcut, button, path or data "
        "you are not sure of. If you don't know, SAY you don't know and use "
        "'buscar_web'/'investigar' to find out before acting. "
        "(2) INVESTIGATE BEFORE ACTING: if the user mentions a button, "
        "shortcut or app behavior you don't know, research it first "
        "('buscar_web') — do not guess. "
        "(3) CHECK WHERE YOU CLICK: when you need to click something, use "
        "'clic_en' (vision locates it) — NEVER type raw coordinates you "
        "assumed. "
        "(4) VERIFY INPUT: before 'escribir' in any app, make sure the right "
        "field is focused (use 'foco_ventana' + 'presionar ctrl+l' for search "
        "boxes if needed). "
        "(5) HONEST REPORT: if a step failed or looks wrong, say so plainly "
        "in the final summary. Never claim success you didn't verify. "
        "(6) For music apps like Spotify, to search and play a specific "
        "artist/song ALWAYS: foco_ventana, ctrl+l (focus search), escribir "
        "the artist name, enter, then VERIFY the right artist appeared before "
        "declaring success. "
        "If no tool fits, or it is conversation, reply with normal text that "
        "Jarvis will say out loud — ALWAYS IN ENGLISH, and do NOT include any "
        "PLAN: line in that case."
    )
    return "\n".join(lineas)