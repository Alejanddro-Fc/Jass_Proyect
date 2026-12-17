# tools.py - Tool catalog for Jass v2.5
# The brain does not run code; it only picks a tool from this list and Jass executes it.

import re
import sys
import os
import time
import base64
import hashlib
import io
import subprocess

import config
import funct as funciones
import hnds as manos
import eyes as ojos
import cdp
from Tools import rmnd as recordatorios


from Tools.archivos import (
    abrir_archivo as _abrir_archivo,
    buscar_archivos as _buscar_archivos,
    consultar_notas as _consultar_notas,
    guardar_nota as _guardar_nota,
    leer_archivo as _leer_archivo,
)


def _ver_pantalla(cerebro, pregunta: str) -> str:
    """Envuelve ojos.ver_pantalla con el cerebro real (se inyecta al arrancar)."""
    return ojos.ver_pantalla(cerebro, pregunta)


def _ejecutar_python(argumento: str) -> str:
    """Ronda 17 (AUTO-PROGRAMACIÓN): Jass se escribe y ejecuta su propio
    código Python para tareas ÚNICAS que ninguna herramienta fija cubre.
    El script se GUARDA en scripts_generados/ (memoria de soluciones) y se
    ejecuta con el mismo Python de Jass (30 s máx). Puede importar los
    módulos del proyecto: cdp (navegador en 2.º plano), manos, config, etc.
    """
    codigo = str(argumento or "").strip()
    if not codigo:
        return "Format error: give the Python code to run."
    if len(codigo) > 8000:
        return "Error: script too long (max 8000 characters)."
    config.SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    nombre = (f"script_{time.strftime('%Y%m%d_%H%M%S')}_"
              f"{hashlib.md5(codigo.encode('utf-8')).hexdigest()[:8]}.py")
    ruta = config.SCRIPTS_DIR / nombre
    ruta.write_text(codigo, encoding="utf-8")
    try:
        # Ronda 34: os ya se importa arriba; aquí solo se usa para el entorno.
        env_script = dict(os.environ)
        env_script["PYTHONPATH"] = str(config.BASE_DIR)   # scripts importan config/cdp/manos...
        r = subprocess.run(
            [sys.executable, str(ruta)],
            capture_output=True, text=True, timeout=30,
            encoding="utf-8", errors="replace",
            cwd=str(config.BASE_DIR), env=env_script,
        )
        salida = (r.stdout or "")[-6000:] or "(no output)"
        errores = (r.stderr or "")[-3000:]
        resumen = (
            f"Script saved: {ruta}\n"
            f"exit code: {r.returncode}\n"
            f"STDOUT:\n{salida}"
        )
        if errores:
            resumen += f"\nSTDERR:\n{errores}"
        return resumen
    except subprocess.TimeoutExpired:
        return (f"Script timed out after 30 s (saved at {ruta}). "
                "It ran too long — keep scripts fast.")
    except Exception as e:
        return f"Error running script: {e}"


def _consultar_scripts() -> str:
    """Ronda 17 (MEMORIA DE SOLUCIONES): lista los scripts que Jass ya se
    escribió y ejecutó, con su descripción (primera línea #). Si el boss pide
    algo parecido a algo ya resuelto, se REUTILIZA en vez de re-inventar."""
    # Ronda 34: la ruta sale de config (antes estaba clavada "Jassv2.5/...",
    # que se rompe si la carpeta del proyecto cambia de nombre).
    etiqueta = f"{config.SCRIPTS_DIR.parent.name}/{config.SCRIPTS_DIR.name}"
    if not config.SCRIPTS_DIR.exists():
        return f"No generated scripts yet ({etiqueta} is empty)."
    lista = sorted(config.SCRIPTS_DIR.glob("script_*.py"), reverse=True)
    if not lista:
        return f"No generated scripts yet ({etiqueta} is empty)."
    lineas = [f"{len(lista)} generated script(s) ({etiqueta}):"]
    for ruta in lista[:15]:
        try:
            primeras = ruta.read_text(encoding="utf-8", errors="replace").splitlines()[:3]
        except Exception:
            primeras = []
        desc = [l.lstrip("# ").strip() for l in primeras
                if l.strip().startswith("#") and len(l.strip()) > 2]
        d = " — ".join(desc[:2]) or "sin descripción"
        lineas.append(f"- {ruta.name}: {d}")
    return "\n".join(lineas)


def _esperar(segundos: str) -> str:
    """Pauses N seconds (for sequences like: open X, wait, close X)."""
    try:
        n = float(str(segundos).replace(",", ".").strip())
    except ValueError:
        n = 3.0
    n = max(0.5, min(n, 30))     # safety cap: 30 s maximum
    time.sleep(n)
    return f"Waited {n:.0f} seconds."


def _validar_coords(x: int, y: int, ancho: int, alto: int) -> bool:
    """Ronda 11.5: una coordenada SOLO es clicable si cae dentro de la imagen
    capturada. El modelo a veces responde en píxeles nativos (1366x768) en vez
    de la imagen reducida (800px) — un clic fuera de la imagen es inventar."""
    return 0 <= x <= ancho and 0 <= y <= alto


def _adaptar_coords(x: int, y: int, W: int, H: int,
                    ancho_nat: int, alto_nat: int) -> tuple | None:
    """Ronda 11.5: la visión a veces responde en píxeles NATIVOS del monitor
    (1366x768) y a veces en píxeles de la imagen reducida (800x449). Convierte
    la respuesta al espacio de la imagen. Devuelve (x, y) válidos o None."""
    if _validar_coords(x, y, W, H):
        return x, y                      # ya estaba en espacio de imagen
    if _validar_coords(x, y, ancho_nat, alto_nat):
        return round(x * W / ancho_nat), round(y * H / alto_nat)
    return None                          # fuera de ambos: no inventar


def _clic_en(cerebro, descripcion: str) -> str:
    """
    CLIC POR VISIÓN (ronda 9): localiza un elemento EN PANTALLA por su
    descripción (ej: 'the search box of the calculator') antes de hacer clic.
    Nunca adivina coordenadas: la visión las encuentra, o responde NO_VISIBLE
    y no se clica nada. Ronda 11.5: valida además que las coordenadas caigan
    dentro de la imagen capturada (los modelos a veces responden en píxeles
    nativos y clicar fuera sería inventar).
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
    # Dimensiones REALES de la imagen reducida (el modelo debe responder ahí)
    try:
        from PIL import Image
        img_pil = Image.open(io.BytesIO(base64.b64decode(b64)))
        W, H = img_pil.size
    except Exception:
        W, H = ojos.VISOR_ANCHO_MAX, 450   # fallback conservador 16:9
    pregunta = (
        f"Look at the screen. Find THIS element: '{descripcion}'. "
        f"Answer EXACTLY with its coordinates 'x,y' (top-left is 0,0; the "
        f"image is {W}px wide and {H}px tall). If the element is NOT visible "
        "on screen, answer exactly 'NO_VISIBLE'. NEVER invent coordinates."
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
    # Espacio nativo de la MISMA región capturada (primario por defecto), no
    # GetSystemMetrics a pelo: así el escalado y el clic van al mismo monitor.
    ancho_nat = ojos.ancho_nativo() or W
    alto_nat = ojos.alto_nativo() or H
    adaptado = _adaptar_coords(x_img, y_img, W, H, ancho_nat, alto_nat)
    if adaptado is None:
        return (f"Vision returned ({x_img},{y_img}) OUTSIDE both the "
                f"captured image ({W}x{H}) and the native screen "
                f"({ancho_nat}x{alto_nat}) — not clicking (never invent). "
                "Describe a smaller, clearly visible element.")
    x_img, y_img = adaptado
    factor = ojos.escala_monitor()
    x_nat, y_nat = int(x_img * factor), int(y_img * factor)
    return manos.clic_pos(f"{x_nat},{y_nat}")


# El cerebro se registra aquí cuando jass.py arranca (evita import circular).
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
        "spotify_buscar": (
            "Search music in Spotify via DEEP LINK (Ronda 11): opens Spotify "
            "DIRECTLY in the search results of the artist/song/album — zero "
            "typing (the synthetic keyboard does NOT reach Spotify's UI, so "
            "use this INSTEAD of ctrl+l/escribir/presionar for any music "
            "request). Argument: the artist, song or album to search.",
            manos.spotify_buscar,
        ),
        "comando_powershell": (
            "Run a real PowerShell command on the system with FULL access to "
            "every file you can reach on this PC: read, modify, create, "
            "delete and search any file or folder you have permission for "
            "(Get-Content, Set-Content/Add-Content, New-Item, Remove-Item, "
            "Copy/Move-Item, Get-ChildItem -Recurse to search, ...). "
            "Relative paths resolve to the project root 'Proyectos.py'; "
            "absolute paths (C:\\Users\\...) work anywhere on the disk. "
            "Argument: the exact command.",
            manos.comando_powershell,
        ),
        "guardar_archivo": (
            "Create or save a text file with content (UTF-8) — ANYWHERE on "
            "the PC you have permission to write. Use this for writing notes, "
            "summaries or any file. Argument format: 'file_name.txt | "
            "content here'. Relative file names are saved in the project "
            "root (Proyectos.py); use full absolute paths (C:\\Users\\...) "
            "to save elsewhere. If the file exists it is overwritten. (For "
            "reading/modifying/deleting any file use comando_powershell.)",
            manos.guardar_archivo,
        ),
        "consultar_notas": (
            "SEARCH MY SECOND BRAIN (Ronda 14): search Aaron's long-term "
            "knowledge notes (his Obsidian vault Segundo-Cerebro — exported "
            "past conversations and knowledge) for a topic and return the "
            "relevant fragments with file paths. USE THIS whenever the user "
            "asks about something you might have talked about before: 'what "
            "did we talk about X', 'search my notes for X', 'remember X' — "
            "do NOT say you don't know until you have searched here. It is "
            "his source of truth. Argument: the topic or question to look "
            "for (e.g. 'Jass rondas', 'playlists', 'gym').",
            _consultar_notas,
        ),
        "guardar_nota": (
            "WRITE A NEW NOTE INTO MY SECOND BRAIN (Ronda 14): save a "
            "permanent markdown note (with today's date) in Aaron's "
            "knowledge vault (Segundo-Cerebro). Use when the user asks to "
            "'save this', 'write it down', 'add this to my notes', or when "
            "you produce a summary worth keeping forever (decisions, "
            "plans, ideas). Argument format: 'title | content'. (For "
            "general files anywhere use guardar_archivo; this one is "
            "specifically for his knowledge vault.)",
            _guardar_nota,
        ),
        "brave_cdp": (
            "CONTROL BRAVE IN THE BACKGROUND (Ronda 16): drives a SEPARATE "
            "Brave profile through Chrome DevTools Protocol — it does NOT "
            "steal the screen focus, does NOT move the mouse, does NOT touch "
            "the keyboard. Perfect while the boss is playing a game or when "
            "he asks to do it 'in the background'. Argument: 'command [extra]' "
            "with commands: open (start the background Brave), "
            "navigate <url> (open a page in his hidden tab), play / pause "
            "(the HTML5 video on the page), status (URL, title and player "
            "state), click <css selector> (click an element of the page), "
            "photo (save a screenshot of the tab to disk), close (shut it "
            "down). Use this INSTEAD of abrir_app/brave + foco_ventana when "
            "the boss is gaming or wants background work.",
            cdp.comando,
        ),
        "ejecutar_python": (
            "WRITE AND RUN YOUR OWN PYTHON (Ronda 17 — AUTO-PROGRAMMING): "
            "for tasks NO fixed tool covers (unique requests, new apps, "
            "anything unusual), you can write a small Python script yourself, "
            "it is SAVED in scripts_generados/ and executed with "
            "Jass's own Python (max 30 s, max 8000 chars). You may import "
            "the project modules: cdp (background Chromium: cdp.iniciar/"
            "navegar/video_play...), manos, config, funciones, plus requests "
            "and the standard library. The FIRST LINE of the script MUST be a "
            "comment describing it: '# Descripcion: what this does' (it is "
            "indexed by consultar_scripts). SAFETY: never delete files "
            "irreversibly, never install packages, never touch .env or API "
            "keys, keep it under 30 seconds. Argument: the complete Python "
            "code.",
            _ejecutar_python,
        ),
        "consultar_scripts": (
            "LIST PREVIOUS SELF-WRITTEN SCRIPTS (Ronda 17 — solution "
            "memory): shows what Jass has already programmed and executed "
            "(with descriptions). USE IT BEFORE writing a new script for a "
            "task similar to one already solved, to REUSE instead of "
            "reinventing. Argument: anything (ignored).",
            lambda _x: _consultar_scripts(),
        ),
        "ver_ventanas": (
            "LIST THE OPEN WINDOWS (Ronda 17): returns the visible windows "
            "with their titles and flags — [ACTIVE] = the one with focus, "
            "[FULLSCREEN] = covers the monitor without a title bar (a game). "
            "Use it to SEE what is actually running before deciding how to "
            "act (e.g. is Discord open? is the boss gaming?). Argument: "
            "anything (ignored).",
            lambda _x: manos.ver_ventanas(),
        ),
        "ver_pantalla": (
            "Take a screenshot and ANALYZE it with AI to answer what is asked "
            "about what is visible. Argument: the question "
            "(e.g. 'what is on screen right now?').",
            lambda pregunta: _ver_pantalla(CEREBRO, pregunta),
        ),
        "buscar_archivos": (
            "FIND FILES IN YOUR PC (Ronda 24): search REAL files in Aaron's "
            "usual folders (Desktop, Documents, Downloads, Proyectos.py, "
            "vault). Supports name words, an exact phrase in quotes "
            "\"plan septiembre\", extension '.pdf' and 'texto:keyword' to "
            "search inside text files. For a specific filename, pass it "
            "literally. To search in a different root use "
            "'en:C:\\ruta | nombre'. Returns ONLY paths that exist, best "
            "first (max 10). NEVER invents paths - if nothing exists, it "
            "says 'Nothing found...' honestly.",
            _buscar_archivos,
        ),
        "leer_archivo": (
            "READ A LOCAL TEXT FILE: reads a file from disk and returns a "
            "brief analysis (size, lines, words, headings) plus its content. "
            "Argument: the full file path. Use after buscar_archivos to "
            "actually read/analyze a file you found.",
            _leer_archivo,
        ),
        "abrir_archivo": (
            "OPEN A LOCAL FILE ON SCREEN: opens the file with the default "
            "Windows app so the boss can see it. Argument: the full file "
            "path. Use after finding/reading a file when the boss wants to "
            "see it.",
            _abrir_archivo,
        ),
        "recordar": (
            "SET A REMINDER / ADD TO THE AGENDA (Ronda 28): the boss asks you "
            "to remind him of something at a time ('recuérdame estudiar a las "
            "6', 'remind me to take the pills in 30 minutes'). You store it "
            "and Jass ANNOUNCES IT OUT LOUD by voice when it is due — even "
            "while the boss is gaming (the announcement is audio only: it does "
            "NOT steal focus, mouse or keyboard). Argument format: 'what | "
            "when'. 'when' accepts natural Spanish: 'en 30 minutos', 'en 2 "
            "horas', 'a las 6 de la tarde', 'a las 17:30', 'manana a las 8', "
            "'pasado manana a las 9'. EXAMPLES: 'estudiar quimica | en 45 "
            "minutos', 'sacar la basura | a las 8 de la noche', 'llamar a mama "
            "| manana a las 10'.",
            lambda arg: recordatorios.AGENDA.agregar_desde_texto(arg),
        ),
        "ver_agenda": (
            "READ THE AGENDA (Ronda 28): list the pending reminders with their "
            "times ('DUE NOW' for the ones already due). Use when the boss "
            "asks 'qué tengo pendiente', 'mi agenda', 'qué recordatorios "
            "tengo'. Argument: anything (ignored).",
            lambda _x: recordatorios.AGENDA.lista_texto(),
        ),
        "cancelar_recordatorio": (
            "CANCEL A REMINDER (Ronda 28): remove a pending reminder by its "
            "number (the # shown by ver_agenda). Argument: the reminder number "
            "(e.g. '2').",
            lambda arg: recordatorios.AGENDA.eliminar_desde_texto(arg),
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
        "abrir_busqueda": (
            "OPEN A WEB SEARCH IN THE BROWSER (Ronda 25): opens the default "
            "browser DIRECTLY on the search results page, FAST — one PowerShell "
            "'Start-Process', no scraping and no simulated typing. Use it "
            "whenever the boss wants to SEE a search on screen ('busca X', "
            "'muéstrame/enséñame X', 'mira a ver X', 'abre X en el navegador'). "
            "Use 'buscar_web' instead only when YOU must READ the results to "
            "answer a question. Argument: what to search for.",
            manos.abrir_busqueda,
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
        "(1) FIRST, exactly one spoken line starting with 'PLAN: ' — VERY "
        "SHORT (MAXIMUM 8 words), just what you will do for the user (e.g. "
        "'PLAN: Certainly, boss. I will look that up.'). NEVER list steps, "
        "paths or commands in the PLAN. "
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
        '{"herramienta":"spotify_buscar","argumento":"<artist or song name>"} '
        '{"herramienta":"esperar","argumento":"8"} '
        '{"herramienta":"clic_en","argumento":"the first SONG result row (the first track, NOT the artist card) to start playing it"} '
        "(one per line, 3 JSONs). 'spotify_buscar' opens Spotify DIRECTLY in "
        "the search results via deep link — do NOT use 'presionar ctrl+l' or "
        "'escribir' for Spotify (the synthetic keyboard never reaches its "
        "UI). 'clic_en' clicks the FIRST SONG row to play it — the big top "
        "card is usually the ARTIST, never click it. IF the user ALSO asks "
        "for FULLSCREEN, insert the tool 'fullscreen' with argument "
        "'spotify' AFTER the 'esperar' (sequence: spotify_buscar, esperar, "
        "fullscreen, clic_en). "
        "AFTER EACH ACTION Jass automatically takes a screenshot and checks "
        "the screen: if it detects the action did NOT work (PROBLEM), it "
        "stops the sequence and says what went wrong — you do NOT need to "
        "call 'ver_pantalla' yourself for that. If an action fails TWICE "
        "(PROBLEM or a tool error), switch method AUTOMATICALLY: for music, "
        "fall back to the keyboard route (foco_ventana spotify, presionar "
        "ctrl+l, escribir the song name, presionar enter). "
        "CHECK WHERE YOU CLICK: when you need to click something, use "
        "'clic_en' (vision locates the element) — NEVER type raw coordinates "
        "you assumed. "
        "ANY information request (search, research, reading a page) MUST end "
        "with a spoken SUMMARY of the key findings INCLUDING the formal "
        "result (the concrete datum: temperature, number, title, name) — "
        "never a bare 'task finished'. "
        "If no tool fits, or it is conversation, reply with normal text that "
        "Jass will say out loud — ALWAYS IN ENGLISH, and do NOT include any "
        "PLAN: line in that case."
    )
    return "\n".join(lineas)