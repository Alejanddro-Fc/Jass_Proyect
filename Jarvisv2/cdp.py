# cdp.py - Control de Brave "por dentro" (Chrome DevTools Protocol)
# Ronda 16 (Fase A, 25/09/26): Jarvis agente de SEGUNDO PLANO.
#
# La idea: en vez de abrir Brave con ventana al frente, clics con el mouse
# real y teclado sintético (que roban el foco y mueven el cursor del usuario),
# Jarvis lanza un PERFIL SEPARADO de Brave con un puerto de depuración y le
# ordena por protocolo (CDP):
#   - navigate <url>    abrir una página en la pestaña de ese perfil
#   - play / pause      reproducir/pausar el video HTML5 de la página
#   - status            URL, título y estado del reproductor
#   - click <selector>  clic sobre un elemento del DOM (sin mouse real)
#   - photo             screenshot de ESA pestaña (no de la pantalla global)
#   - close             apagar El Brave del segundo plano
#
# Solo depende de 'requests' y de la biblioteca estándar (el cliente
# WebSocket RFC 6455 está implementado aquí mismo, ~100 líneas; no hay que
# instalar nada). Comandos CDP que se usan:
#   Page.navigate, Page.captureScreenshot, Runtime.evaluate.
#
# IMPORTANTE (diseño): este módulo NUNCA toca el mouse, el teclado ni el
# foco de Windows. Su "aura" es la pestaña del perfil dedicado: Jarvis ve lo
# que pasa ahí (screenshot de pestaña) y actúa ahí (DOM) — literalmente un
# agente con mouse, teclado y pantalla propios dentro del navegador.

import base64
import json
import os
import socket
import struct
import subprocess
import time
from pathlib import Path

import requests

import config

# Estado del módulo: qué perfil/puerto dejar activos entre órdenes.
_PUERTO_ACTIVO = None
_PERFIL_ACTIVO = None
_PROCESO = None

_ID_CMD = 0          # contador de ids de comandos CDP


# ── Localizar navegador Chromium ──────────────────────────────────────
def _exe_navegador(nombre: str) -> str | None:
    """Ruta al ejecutable de un navegador Chromium en carpetas estándar.
    Ronda 17: soporta brave, chrome y edge (mismo protocolo CDP): un solo
    mecanismo de segundo plano para los tres.""" 
    sub = {
        "brave":  [Path("BraveSoftware", "Brave-Browser", "Application", "brave.exe")],
        "chrome": [Path("Google", "Chrome", "Application", "chrome.exe")],
        "edge":   [Path("Microsoft", "Edge", "Application", "msedge.exe")],
    }
    rutas = sub.get(str(nombre or "").lower(), [])
    raices = [
        Path(os.environ.get("LOCALAPPDATA", "")),
        Path(os.environ.get("PROGRAMFILES", "")),
        Path(os.environ.get("PROGRAMFILES(X86)", "")),
        Path(os.environ.get("ProgramW6432", "")),
    ]
    for raiz in raices:
        for rel in rutas:
            candidato = raiz / rel
            if candidato.exists():
                return str(candidato)
    return None


def _exe_brave() -> str | None:
    """Compatibilidad: alias del modo por defecto."""
    return _exe_navegador("brave")


# ── Minicliente WebSocket (RFC 6455, sin dependencias) ─────────────────
def _ws_abrir(url_ws: str, puerto: int, tiempo: float = 12.0) -> socket.socket:
    """Handshake HTTP Upgrade contra el endpoint ws del target CDP.
    Se manda el request-target en FORMA-ORIGEN (/devtools/page/<id>): si se
    enviara 'GET ws://...' completo, Brave responde 404 (verificado en vivo,
    Ronda 16)."""
    try:
        from urllib.parse import urlparse
        ruta = urlparse(url_ws).path or "/"
    except Exception:
        ruta = url_ws
    s = socket.create_connection(("127.0.0.1", int(puerto)), timeout=tiempo)
    try:
        clave = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {ruta} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{puerto}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {clave}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        s.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            trozo = s.recv(4096)
            if not trozo:
                raise ConnectionError("WS handshake: conexión cerrada")
            buf += trozo
        if b" 101 " not in buf.split(b"\r\n", 1)[0]:
            raise ConnectionError(f"WS handshake rechazado: {buf[:80]!r}")
        return s
    except Exception:
        s.close()
        raise


def _ws_enviar(s: socket.socket, payload: bytes) -> None:
    """Envía un frame de texto enmascarado (client→server siempre con máscara)."""
    header = bytearray([0x81])            # FIN + opcode texto
    largo = len(payload)
    if largo < 126:
        header.append(0x80 | largo)
    elif largo < 65536:
        header.append(0x80 | 126)
        header += struct.pack(">H", largo)
    else:
        header.append(0x80 | 127)
        header += struct.pack(">Q", largo)
    mascara = os.urandom(4)
    header += mascara
    datos = bytes(b ^ mascara[i % 4] for i, b in enumerate(payload))
    s.sendall(bytes(header) + datos)


def _ws_recibir(s: socket.socket) -> str:
    """Recibe UN mensaje completo (maneja frames fragmentados, ping y close)."""
    def _leer(n: int) -> bytes:
        datos = b""
        while len(datos) < n:
            trozo = s.recv(n - len(datos))
            if not trozo:
                raise ConnectionError("WS: conexión cerrada por el peer")
            datos += trozo
        return datos

    mensaje = b""
    while True:
        b0, b1 = _leer(2)
        fin = b0 & 0x80
        opcode = b0 & 0x0F
        tiene_mascara = b1 & 0x80
        largo = b1 & 0x7F
        if largo == 126:
            largo = struct.unpack(">H", _leer(2))[0]
        elif largo == 127:
            largo = struct.unpack(">Q", _leer(8))[0]
        if tiene_mascara:
            key = _leer(4)
            cuerpo = bytes(b ^ key[i % 4] for i, b in enumerate(_leer(largo)))
        else:
            cuerpo = _leer(largo)

        if opcode == 0x9:                      # ping → responder pong (con máscara)
            s.sendall(bytes([0x8A, 0x80]) + os.urandom(4))
            continue
        if opcode == 0x8:                      # close
            raise ConnectionError("WS: cerrado por el peer")
        if opcode in (0x1, 0x2):               # texto/binario comienza mensaje
            mensaje = cuerpo
        elif opcode == 0x0:                    # continuación
            mensaje += cuerpo
        if fin:
            return mensaje.decode("utf-8", "replace")


# ── Acceso HTTP al CDP ─────────────────────────────────────────────────
def _base(puerto: int) -> str:
    return f"http://127.0.0.1:{int(puerto)}"


def _en_cdp(puerto: int | None = None) -> bool:
    """¿Hay un Brave con depuración activa en el puerto?"""
    puerto = puerto or config.CDP_PUERTO
    try:
        r = requests.get(f"{_base(puerto)}/json/version", timeout=3)
        return r.status_code == 200
    except Exception:
        return False


def _cabeceras():
    return {"User-Agent": "jarvis-cdp/1.0"}


def _tab_url_ws(puerto: int) -> str:
    """Devuelve el webSocketDebuggerUrl de una pestaña 'page'; la crea si
    no hay ninguna (no cuenta las pestañas devtools:// ni el panel)."""
    r = requests.get(f"{_base(puerto)}/json", timeout=5, headers=_cabeceras())
    targets = r.json()
    for t in targets:
        if t.get("type") == "page" and not str(t.get("url", "")).startswith("devtools://"):
            return t["webSocketDebuggerUrl"]
    # No hay pestaña utilizable → crear una en blanco
    try:
        r2 = requests.put(f"{_base(puerto)}/json/new", json={"url": "about:blank"},
                          timeout=5, headers=_cabeceras())
    except Exception:
        r2 = requests.get(f"{_base(puerto)}/json/new?about:blank",
                          timeout=5, headers=_cabeceras())
    r2.raise_for_status()
    return r2.json()["webSocketDebuggerUrl"]


def _cmd(puerto: int, metodo: str, params: dict | None = None,
         tiempo: float = 12.0) -> dict:
    """Envía un comando CDP por WebSocket y espera su respuesta (por id)."""
    global _ID_CMD
    _ID_CMD += 1
    mid = _ID_CMD
    url_ws = _tab_url_ws(puerto)
    s = _ws_abrir(url_ws, puerto, tiempo=tiempo)
    try:
        s.settimeout(tiempo)
        _ws_enviar(s, json.dumps({
            "id": mid,
            "method": metodo,
            "params": params or {},
        }).encode("utf-8"))
        while True:
            msg = json.loads(_ws_recibir(s))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {metodo}: {msg['error']}")
                return msg.get("result", {})
    finally:
        try:
            s.close()
        except Exception:
            pass


def _puerto() -> int:
    return _PUERTO_ACTIVO or config.CDP_PUERTO


def _asegurar_iniciado() -> str | None:
    if not _en_cdp(_puerto()):
        return iniciar()
    return None


# ── API pública (lo que usa la herramienta brave_cdp) ──────────────────
def iniciar(navegador: str = "brave", puerto: int | None = None,
            perfil: str | Path | None = None) -> str:
    """Lanza un navegador Chromium (brave/chrome/edge, Ronda 17) con perfil
    dedicado, minimizado y con depuración. En su propia ventana (minimizada,
    nunca al frente) y NUNCA toca el foco/mouse/teclado del usuario."""
    global _PUERTO_ACTIVO, _PERFIL_ACTIVO, _PROCESO
    puerto = puerto or config.CDP_PUERTO
    perfil = Path(perfil) if perfil else config.CDP_PERFIL
    if _en_cdp(puerto):
        _PUERTO_ACTIVO, _PERFIL_ACTIVO = puerto, perfil
        return f"{navegador} CDP ya está activo en el puerto {puerto}."
    if navegador.lower() not in ("brave", "chrome", "edge"):
        return (f"Error: browser '{navegador}' not supported. "
                "Use brave, chrome or edge.")
    exe = _exe_navegador(navegador)
    if not exe:
        return (f"Error: {navegador} not found (no install folder detected). "
                "Install it or check the path.")
    perfil.mkdir(parents=True, exist_ok=True)
    flags = [
        exe,
        f"--remote-debugging-port={puerto}",
        f"--user-data-dir={perfil}",
        "--no-first-run",
        "--no-default-browser-check",
        "--autoplay-policy=no-user-gesture-required",     # play() sin gesto del usuario
        "--disable-backgrounding-occluded-windows",       # sigue renderizando minimizado
        "--start-minimized",                              # no molesta la pantalla del boss
    ]
    try:
        _PROCESO = subprocess.Popen(flags, creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception as e:
        return f"Error launching {navegador}: {e}"
    for _ in range(40):                                  # hasta ~20 s para arrancar
        time.sleep(0.5)
        if _en_cdp(puerto):
            _PUERTO_ACTIVO, _PERFIL_ACTIVO = puerto, perfil
            return (f"{navegador} CDP ready on port {puerto} (hidden minimized "
                    "window, separate profile).")
    return ("Error: the browser did not expose the debugging port in time. "
            "Check the profile folder is not locked.")


def navegar(url: str, puerto: int | None = None) -> str:
    """Abre una URL en la pestaña del perfil CDP (sin tocar la pantalla)."""
    err = _asegurar_iniciado()
    if err:
        return err
    puerto = puerto or _puerto()
    try:
        r = _cmd(puerto, "Page.navigate", {"url": str(url).strip()}, tiempo=15)
        return f"Navigating the background tab to: {url}"
    except Exception as e:
        return f"Error navigating: {e}"


def eval_js(expresion: str, puerto: int | None = None) -> str:
    """Ejecuta JavaScript en la pestaña y devuelve su valor (string)."""
    err = _asegurar_iniciado()
    if err:
        return err
    puerto = puerto or _puerto()
    try:
        res = _cmd(puerto, "Runtime.evaluate", {
            "expression": expresion,
            "returnByValue": True,
            "awaitPromise": True,
        }, tiempo=15)
        if "exceptionDetails" in res:
            return f"JS error: {json.dumps(res['exceptionDetails'])[:120]}"
        val = res.get("result", {}).get("value")
        return str(val) if val is not None else "undefined"
    except Exception as e:
        return f"Error evaluating JS: {e}"


def titulo(puerto: int | None = None) -> str:
    return eval_js("document.title", puerto)


def url_actual(puerto: int | None = None) -> str:
    return eval_js("location.href", puerto)


def clic_selector(selector: str, puerto: int | None = None) -> str:
    """Clic sobre el/los elementos que coinciden con un selector CSS.
    Es un clic sobre el DOM (el evento onClick de la página), NO toca el
    mouse real de Windows."""
    selector = str(selector or "").strip()
    if not selector:
        return "Format error: give a CSS selector (e.g. '.ytp-play-button')."
    exp = (
        f"(() => {{"
        f"const els = document.querySelectorAll({json.dumps(selector)});"
        f"if (!els.length) return 'NOT_FOUND';"
        f"els.forEach(e => e.click());"
        f"return 'CLICKED ' + els.length;"
        f"}})()"
    )
    r = eval_js(exp, puerto)
    if r.startswith("CLICKED") or r.startswith("Error"):
        return r
    return f"Clicked: {r}"


def video_estado(puerto: int | None = None) -> dict:
    """Estado del reproductor de video HTML5 de la pestaña (si hay)."""
    exp = (
        "(() => {"
        "const v = document.querySelector('video');"
        "if (!v) return {video: false};"
        "return {video: true, pausado: v.paused, "
        "tiempo: Math.round(v.currentTime || 0), "
        "duracion: Math.round(v.duration || 0)};"
        "})()"
    )
    try:
        r = eval_js(exp, puerto)
        if r.startswith("Error") or r in ("undefined",):
            return {"video": False, "error": r}
        import ast
        return ast.literal_eval(r)
    except Exception as e:
        return {"video": False, "error": str(e)}


def video_play(puerto: int | None = None) -> str:
    exp = (
        "(async () => {"
        "const v = document.querySelector('video');"
        "if (!v) return 'NO_VIDEO';"
        "try { await v.play(); return 'PLAYING'; }"
        "catch (e) { return 'BLOCKED: ' + e.name; }"
        "})()"
    )
    return eval_js(exp, puerto)


def video_pausa(puerto: int | None = None) -> str:
    exp = (
        "(() => {"
        "const v = document.querySelector('video');"
        "if (!v) return 'NO_VIDEO';"
        "v.pause();"
        "return 'PAUSED';"
        "})()"
    )
    return eval_js(exp, puerto)


def estado(puerto: int | None = None) -> str:
    """Resumen legible para el cerebro: dónde está la pestaña y el video."""
    err = _asegurar_iniciado()
    if err:
        return err
    puerto = puerto or _puerto()
    t = titulo(puerto)
    u = url_actual(puerto)
    v = video_estado(puerto)
    linea = f"Background tab: '{t}' at {u}"
    if v.get("video"):
        linea += (f" — player: {'PAUSED' if v['pausado'] else 'PLAYING'}, "
                  f"{v.get('tiempo', 0)}s / {v.get('duracion', 0)}s")
    else:
        linea += " — no HTML5 video on this page"
    return linea


def screenshot_png(puerto: int | None = None,
                   guardar: str | Path | None = None) -> str:
    """Captura de la PESTAÑA (no de la pantalla del usuario) en PNG.
    Devuelve base64; si 'guardar' se da, también escribe el archivo."""
    err = _asegurar_iniciado()
    if err:
        return err
    puerto = puerto or _puerto()
    try:
        r = _cmd(puerto, "Page.captureScreenshot", {"format": "png"},
                 tiempo=30)
        b64 = r.get("data", "")
        if not b64:
            return "Error: empty screenshot."
        if guardar:
            ruta = Path(guardar)
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_bytes(base64.b64decode(b64))
            return f"Screenshot of the background tab saved: {ruta} ({len(b64) // 1024} KB)"
        return b64
    except Exception as e:
        return f"Error capturing screenshot: {e}"


def _pids_de_este_cdp(puerto: int) -> list:
    """Ronda 22: devuelve SOLO los PIDs de los brave.exe que son NUESTRO
    perfil CDP (los que llevan '--remote-debugging-port=<puerto>' o el
    perfil temporal en la línea de comandos)."""
    pids = []
    try:
        salida = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process -Filter \"Name='brave.exe'\" "
             "| Where-Object { $_.CommandLine -match "
             f"'remote-debugging-port=:?{puerto}' -or $_.CommandLine -match "
             f"'--user-data-dir=.*_cdp' }} | Select-Object -ExpandProperty ProcessId)"],
            capture_output=True, text=True, timeout=20)
        for linea in (salida.stdout or "").split():
            if linea.strip().isdigit():
                pids.append(int(linea.strip()))
    except Exception:
        pass
    return pids


def cerrar(puerto: int | None = None) -> str:
    """Apaga el Brave del segundo plano (mata el proceso del perfil CDP).

    Ronda 22 — AVISO IMPORTANTE: la versión anterior, cuando no tenía el handle
    del proceso, hacía un taskkill POR NOMBRE de imagen, lo que mata TODOS los
    navegadores del jefe, incluido el que puede estar jugando. Ahora NUNCA se
    hace un taskkill indiscriminado: si no podemos identificar con certeza
    nuestros propios PIDs, no matamos nada y lo decimos."""
    global _PUERTO_ACTIVO, _PERFIL_ACTIVO, _PROCESO
    puerto = puerto or (_PUERTO_ACTIVO or config.CDP_PUERTO)

    matados = []
    if _PROCESO and _PROCESO.poll() is None:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(_PROCESO.pid)],
                           capture_output=True, timeout=10)
            matados.append(_PROCESO.pid)
        except Exception:
            pass
    else:
        # sin handle: buscamos SOLO los procesos de nuestro puerto CDP
        for pid in _pids_de_este_cdp(puerto):
            try:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                               capture_output=True, timeout=10)
                matados.append(pid)
            except Exception:
                pass

    _PROCESO = None
    _PUERTO_ACTIVO = None
    _PERFIL_ACTIVO = None
    if not matados:
        return ("Background Brave closed. (nada que matar: no encontré mis "
                "propios procesos CDP — y NO toqué los del jefe)")
    return f"Background Brave closed (PIDs {', '.join(map(str, matados))})."


def comando(texto: str) -> str:
    """Entrada de la herramienta 'brave_cdp': parsea 'comando [argumentos]'."""
    texto = str(texto or "").strip()
    if not texto:
        return ("Usage: brave_cdp ['open' | 'navigate <url>' | 'play' | "
                "'pause' | 'status' | 'click <css selector>' | 'photo' | "
                "'close']")
    cmd, _, resto = texto.partition(" ")
    cmd = cmd.lower().strip()
    resto = resto.strip()

    if cmd == "open":
        return iniciar()
    if cmd == "navigate":
        if not resto:
            return "Format error: brave_cdp navigate <url>"
        return navegar(resto)
    if cmd == "play":
        return video_play()
    if cmd == "pause":
        return video_pausa()
    if cmd == "status":
        return estado()
    if cmd == "click":
        return clic_selector(resto)
    if cmd == "photo":
        ruta = config.BASE_DIR / "cdp_capturas" / "cdp_ultima.png"
        return screenshot_png(guardar=ruta)
    if cmd == "close":
        return cerrar()
    return (f"Unknown CDP command '{cmd}'. Commands: open, navigate <url>, "
            "play, pause, status, click <css selector>, photo, close.")