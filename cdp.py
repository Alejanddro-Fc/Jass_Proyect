# cdp.py - Brave/Chrome/Edge control via Chrome DevTools Protocol (background tab)
#
# Launches a separate Chromium profile with a debug port and controls it by CDP
# (navigate, play/pause HTML5 video, click DOM selectors, screenshot of that tab).
# It never moves the mouse/keyboard or steals focus from the user's desktop.

import base64
import json
import os
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

import requests

import config

# ── Tunables ───────────────────────────────────────────────────────────
NAVEGADORES = ("brave", "chrome", "edge")
_ALIAS = {
    "brave-browser": "brave",
    "google-chrome": "chrome",
    "google chrome": "chrome",
    "msedge": "edge",
    "microsoft edge": "edge",
}
_WS_MAX_BYTES = 32 * 1024 * 1024   # refuse absurd frames (memory guard)
_INICIAR_ESPERA = 20.0             # default seconds to wait for the debug port
_INICIAR_PASO = 0.25               # poll interval while waiting

# Module state: which profile/port/browser stays active between commands.
_LOCK = threading.RLock()
_PUERTO_ACTIVO = None
_PERFIL_ACTIVO = None
_PROCESO = None
_NAVEGADOR_ACTIVO = None
_ID_CMD = 0                        # CDP command id counter


class CdpError(RuntimeError):
    """Controlled CDP failure (bad handshake, unexpected reply, etc.)."""


# ── Locate a Chromium browser ─────────────────────────────────────────
def _exe_navegador(nombre: str) -> str | None:
    """Path to a Chromium browser executable in the usual install folders."""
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
    """Compatibility alias for the default browser."""
    return _exe_navegador("brave")


def _normalizar_navegador(nombre: str) -> str | None:
    """'msedge'/'Brave-Browser' -> 'edge'/'brave', or None if unsupported."""
    limpio = str(nombre or "brave").strip().lower()
    limpio = _ALIAS.get(limpio, limpio)
    return limpio if limpio in NAVEGADORES else None


# ── Minimal WebSocket client (RFC 6455, no dependencies) ──────────────
def _ws_abrir(url_ws: str, puerto: int, tiempo: float = 12.0) -> socket.socket:
    """HTTP Upgrade handshake against the CDP target's ws endpoint.

    The request-target must be in ORIGIN form (/devtools/page/<id>): sending
    a full 'GET ws://...' makes Brave answer 404 (verified live).
    """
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
                raise ConnectionError("WS handshake: connection closed")
            buf += trozo
        if b" 101 " not in buf.split(b"\r\n", 1)[0]:
            raise ConnectionError(f"WS handshake rejected: {buf[:80]!r}")
        return s
    except Exception:
        s.close()
        raise


def _ws_frame(opcode: int, payload: bytes = b"") -> bytes:
    """Build one masked client frame (client→server frames are always masked)."""
    cabecera = bytearray([0x80 | (opcode & 0x0F)])   # FIN + opcode
    largo = len(payload)
    if largo < 126:
        cabecera.append(0x80 | largo)
    elif largo < 65536:
        cabecera.append(0x80 | 126)
        cabecera += struct.pack(">H", largo)
    else:
        cabecera.append(0x80 | 127)
        cabecera += struct.pack(">Q", largo)
    mascara = os.urandom(4)
    cabecera += mascara
    datos = bytearray(payload)
    for i in range(len(datos)):
        datos[i] ^= mascara[i % 4]
    return bytes(cabecera) + bytes(datos)


def _ws_enviar(s: socket.socket, payload: bytes) -> None:
    """Send one masked text frame."""
    s.sendall(_ws_frame(0x1, payload))


def _ws_recibir(s: socket.socket) -> str:
    """Receive ONE whole message (handles fragmentation, ping and close)."""
    def _leer(n: int) -> bytes:
        datos = b""
        while len(datos) < n:
            trozo = s.recv(n - len(datos))
            if not trozo:
                raise ConnectionError("WS: connection closed by the peer")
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
        if largo > _WS_MAX_BYTES:
            raise CdpError(f"WS frame too large ({largo} bytes).")
        if tiene_mascara:
            clave = _leer(4)
            cuerpo = bytes(b ^ clave[i % 4] for i, b in enumerate(_leer(largo)))
        else:
            cuerpo = _leer(largo)

        if opcode == 0x9:                      # ping → pong (echo the payload)
            s.sendall(_ws_frame(0xA, cuerpo))
            continue
        if opcode == 0xA:                      # pong → ignore
            continue
        if opcode == 0x8:                      # close
            raise CdpError("WS: closed by the peer")
        if opcode in (0x1, 0x2):               # text/binary starts a message
            mensaje = cuerpo
        elif opcode == 0x0:                    # continuation
            mensaje += cuerpo
        if fin:
            return mensaje.decode("utf-8", "replace")


# ── HTTP access to CDP ────────────────────────────────────────────────
def _base(puerto: int) -> str:
    return f"http://127.0.0.1:{int(puerto)}"


def _en_cdp(puerto: int | None = None, tiempo: float = 3.0) -> bool:
    """Is there a Chromium with debugging enabled on that port?"""
    puerto = int(puerto or config.CDP_PUERTO)
    try:
        r = requests.get(f"{_base(puerto)}/json/version", timeout=tiempo)
        return r.status_code == 200
    except Exception:
        return False


def _cabeceras() -> dict:
    return {"User-Agent": "jass-cdp/1.0"}


def _tab_url_ws(puerto: int) -> str:
    """Return the webSocketDebuggerUrl of a 'page' target (create one if none)."""
    r = requests.get(f"{_base(puerto)}/json", timeout=5, headers=_cabeceras())
    r.raise_for_status()
    for t in r.json():
        if t.get("type") == "page" and not str(t.get("url", "")).startswith("devtools://"):
            ws = t.get("webSocketDebuggerUrl")
            if ws:
                return ws
    # No usable tab → create a blank one
    try:
        r2 = requests.put(f"{_base(puerto)}/json/new", json={"url": "about:blank"},
                          timeout=5, headers=_cabeceras())
    except Exception:
        r2 = requests.get(f"{_base(puerto)}/json/new?about:blank",
                          timeout=5, headers=_cabeceras())
    r2.raise_for_status()
    ws = r2.json().get("webSocketDebuggerUrl")
    if not ws:
        raise CdpError("CDP: could not create a tab (no webSocketDebuggerUrl).")
    return ws


def _siguiente_id() -> int:
    global _ID_CMD
    with _LOCK:
        _ID_CMD += 1
        return _ID_CMD


def _cmd(puerto: int, metodo: str, params: dict | None = None,
         tiempo: float = 12.0) -> dict:
    """Send one CDP command over WebSocket and wait for the matching reply."""
    mid = _siguiente_id()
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
            if msg.get("id") != mid:
                continue                        # event or stale reply
            if "error" in msg:
                raise CdpError(f"CDP {metodo}: {msg['error']}")
            return msg.get("result", {})
    finally:
        try:
            s.close()
        except Exception:
            pass


# ── Active-state helpers ──────────────────────────────────────────────
def _puerto() -> int:
    with _LOCK:
        return int(_PUERTO_ACTIVO or config.CDP_PUERTO)


def _resolver_puerto(puerto: int | None = None) -> int:
    """Explicit port wins; otherwise the currently active one."""
    return int(puerto) if puerto else _puerto()


def _fijar_estado(puerto: int, perfil: str | Path | None = None,
                  navegador: str | None = None, proceso=None) -> None:
    global _PUERTO_ACTIVO, _PERFIL_ACTIVO, _NAVEGADOR_ACTIVO, _PROCESO
    with _LOCK:
        _PUERTO_ACTIVO = int(puerto)
        if perfil is not None:
            _PERFIL_ACTIVO = str(Path(perfil))
        if navegador is not None:
            _NAVEGADOR_ACTIVO = navegador
        if proceso is not None:
            _PROCESO = proceso


def _asegurar_iniciado(puerto: int | None = None) -> str | None:
    """Start the browser if needed. Returns an error message, or None on success."""
    puerto = _resolver_puerto(puerto)
    if _en_cdp(puerto):
        return None
    msg = iniciar(puerto=puerto)
    return msg if msg.lower().startswith("error") else None


# ── Public API (used by the brave_cdp tool) ───────────────────────────
def iniciar(navegador: str = "brave", puerto: int | None = None,
            perfil: str | Path | None = None,
            espera: float = _INICIAR_ESPERA) -> str:
    """Launch a Chromium browser with a dedicated, minimized debug profile.

    It opens in its own (minimized) window and never touches the user's
    focus, mouse or keyboard. ``espera`` bounds the startup wait (seconds).
    """
    global _PROCESO
    pedido = str(navegador or "brave")
    navegador = _normalizar_navegador(pedido)
    if not navegador:
        return (f"Error: browser '{pedido}' not supported. "
                "Use brave, chrome or edge.")
    puerto = _resolver_puerto(puerto)
    perfil = Path(perfil or config.CDP_PERFIL)

    if _en_cdp(puerto):
        _fijar_estado(puerto, perfil, navegador)
        return f"{navegador} CDP is already active on port {puerto}."

    exe = _exe_navegador(navegador)
    if not exe:
        return (f"Error: {navegador} not found (no install folder detected). "
                "Install it or check the path.")
    try:
        perfil.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        return f"Error: cannot create the CDP profile folder {perfil}: {e}"

    flags = [
        exe,
        f"--remote-debugging-port={puerto}",
        f"--user-data-dir={perfil}",
        "--no-first-run",
        "--no-default-browser-check",
        "--autoplay-policy=no-user-gesture-required",     # play() without a gesture
        "--disable-backgrounding-occluded-windows",       # keeps rendering minimized
        "--start-minimized",                              # never covers the screen
    ]
    try:
        proceso = subprocess.Popen(flags, creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception as e:
        return f"Error launching {navegador}: {e}"
    with _LOCK:
        _PROCESO = proceso

    limite = time.monotonic() + max(1.0, float(espera))
    while time.monotonic() < limite:
        if _en_cdp(puerto, tiempo=1.5):
            _fijar_estado(puerto, perfil, navegador)
            return (f"{navegador} CDP ready on port {puerto} (hidden minimized "
                    "window, separate profile).")
        if proceso.poll() is not None:
            with _LOCK:
                _PROCESO = None
            return (f"Error: {navegador} exited immediately "
                    f"(code {proceso.returncode}). Profile locked or blocked?")
        time.sleep(_INICIAR_PASO)

    # Timed out: do not keep a half-started browser we cannot track.
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proceso.pid)],
                       capture_output=True, timeout=10)
    except Exception:
        pass
    with _LOCK:
        _PROCESO = None
    return (f"Error: {navegador} did not expose the debugging port in "
            f"{espera:.0f}s. Check that the profile folder is not locked.")


def navegar(url: str, puerto: int | None = None) -> str:
    """Open a URL in the CDP profile tab (without touching the screen)."""
    err = _asegurar_iniciado(puerto)
    if err:
        return err
    puerto = _resolver_puerto(puerto)
    objetivo = str(url or "").strip()
    if not objetivo:
        return "Format error: navigate <url>"
    try:
        _cmd(puerto, "Page.navigate", {"url": objetivo}, tiempo=15)
        return f"Navigating the background tab to: {objetivo}"
    except Exception as e:
        return f"Error navigating: {e}"


def eval_js(expresion: str, puerto: int | None = None) -> str:
    """Run JavaScript in the tab and return its value as a string."""
    err = _asegurar_iniciado(puerto)
    if err:
        return err
    puerto = _resolver_puerto(puerto)
    try:
        res = _cmd(puerto, "Runtime.evaluate", {
            "expression": str(expresion),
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
    """Click every DOM element matching a CSS selector (no real mouse use)."""
    selector = str(selector or "").strip()
    if not selector:
        return "Format error: give a CSS selector (e.g. '.ytp-play-button')."
    err = _asegurar_iniciado(puerto)
    if err:
        return err
    puerto = _resolver_puerto(puerto)
    exp = (
        "(() => {"
        f"const els = document.querySelectorAll({json.dumps(selector)});"
        "if (!els.length) return JSON.stringify({found: 0, clicked: 0});"
        "let clicked = 0;"
        "els.forEach(e => { try { e.click(); clicked++; } catch (_) {} });"
        "return JSON.stringify({found: els.length, clicked});"
        "})()"
    )
    r = eval_js(exp, puerto)
    if r.startswith("Error") or r.startswith("JS error") or r == "undefined":
        return r
    try:
        datos = json.loads(r)
    except (TypeError, ValueError):
        return f"Clicked (unexpected reply): {r[:120]}"
    if not isinstance(datos, dict) or not datos.get("found"):
        return f"NOT_FOUND: no element matches {selector!r}."
    return (f"Clicked {datos.get('clicked', 0)} of {datos['found']} "
            f"element(s) matching {selector!r}.")


def video_estado(puerto: int | None = None) -> dict:
    """State of the tab's HTML5 video player (if any).

    The JS side returns JSON, so no Python literal parsing of JS objects is
    needed (NaN/Infinity/null can no longer break the parser).
    """
    err = _asegurar_iniciado(puerto)
    if err:
        return {"video": False, "error": err}
    puerto = _resolver_puerto(puerto)
    exp = (
        "(() => {"
        "const v = document.querySelector('video');"
        "if (!v) return JSON.stringify({video: false});"
        "const dur = Number.isFinite(v.duration) ? Math.round(v.duration) : 0;"
        "return JSON.stringify({video: true, pausado: !!v.paused,"
        " tiempo: Math.round(v.currentTime || 0), duracion: dur});"
        "})()"
    )
    r = eval_js(exp, puerto)
    if r.startswith("Error") or r.startswith("JS error") or r == "undefined":
        return {"video": False, "error": r}
    try:
        datos = json.loads(r)
    except (TypeError, ValueError) as e:
        return {"video": False, "error": f"Unparseable player state: {e}"}
    if not isinstance(datos, dict):
        return {"video": False, "error": "Unexpected player state."}
    return datos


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
    """Human-readable summary for the brain: where the tab is and the video."""
    err = _asegurar_iniciado(puerto)
    if err:
        return err
    puerto = _resolver_puerto(puerto)
    t = titulo(puerto)
    u = url_actual(puerto)
    v = video_estado(puerto)
    linea = f"Background tab: '{t}' at {u}"
    if v.get("video"):
        linea += (f" — player: {'PAUSED' if v.get('pausado') else 'PLAYING'}, "
                  f"{v.get('tiempo', 0)}s / {v.get('duracion', 0)}s")
    else:
        extra = f" ({v['error']})" if v.get("error") else ""
        linea += f" — no HTML5 video on this page{extra}"
    return linea


def screenshot_png(puerto: int | None = None,
                   guardar: str | Path | None = None) -> str:
    """Screenshot of the TAB (not the user's screen) in PNG, as base64.

    If ``guardar`` is given, the PNG is also written to that path.
    """
    err = _asegurar_iniciado(puerto)
    if err:
        return err
    puerto = _resolver_puerto(puerto)
    try:
        r = _cmd(puerto, "Page.captureScreenshot", {"format": "png"}, tiempo=30)
        b64 = r.get("data", "")
        if not b64:
            return "Error: empty screenshot."
        if guardar:
            ruta = Path(guardar)
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_bytes(base64.b64decode(b64))
            return (f"Screenshot of the background tab saved: {ruta} "
                    f"({len(b64) // 1024} KB)")
        return b64
    except Exception as e:
        return f"Error capturing screenshot: {e}"


# ── Process identification (never kill the user's own browsers) ───────
def _esc_ps(texto: str) -> str:
    """Escape a value for a PowerShell single-quoted string."""
    return str(texto).replace("'", "''")


def _perfiles_conocidos() -> list[str]:
    with _LOCK:
        activo = _PERFIL_ACTIVO
    vistas = [activo, str(config.CDP_PERFIL)]
    unicos: list[str] = []
    for p in vistas:
        if not p:
            continue
        ruta = os.path.normcase(os.path.abspath(str(p)))
        if ruta not in unicos:
            unicos.append(ruta)
    return unicos


def _pids_de_este_cdp(puerto: int | None = None) -> list[int]:
    """PIDs of Chromium processes that belong to OUR CDP instance only.

    Matches any Chromium executable (brave.exe/chrome.exe/msedge.exe) whose
    command line has our debug port or exactly our profile folder — never by
    image name alone.
    """
    puerto = _resolver_puerto(puerto)
    perfiles = ", ".join(f"'{_esc_ps(p)}'" for p in _perfiles_conocidos())
    ps = rf"""
$puerto = {int(puerto)}
$perfiles = @({perfiles})
Get-CimInstance Win32_Process | ForEach-Object {{
  $p = $_
  if ($p.Name -notin @('brave.exe','chrome.exe','msedge.exe')) {{ return }}
  if (-not $p.CommandLine) {{ return }}
  $nuestro = $p.CommandLine -match ('--remote-debugging-port=' + $puerto + '(\s|$)')
  if (-not $nuestro) {{
    foreach ($dir in $perfiles) {{
      if ($p.CommandLine -match ('--user-data-dir="?' + [regex]::Escape($dir) + '"?(\s|$)')) {{
        $nuestro = $true
        break
      }}
    }}
  }}
  if ($nuestro) {{ $p.ProcessId }}
}}
"""
    pids: list[int] = []
    try:
        salida = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=25,
        )
        for linea in (salida.stdout or "").split():
            if linea.strip().isdigit():
                pid = int(linea.strip())
                if pid not in pids:
                    pids.append(pid)
    except Exception:
        pass
    return pids


def cerrar(puerto: int | None = None) -> str:
    """Shut down the background CDP browser (its profile process only).

    Safety: it never does a kill-by-image-name (that would kill the user's own
    browsers). If our PIDs cannot be identified, nothing is killed. The module
    state is only forgotten once the debug port is actually down.
    """
    global _PROCESO, _PUERTO_ACTIVO, _PERFIL_ACTIVO, _NAVEGADOR_ACTIVO
    puerto = _resolver_puerto(puerto)

    objetivo: list[int] = []
    with _LOCK:
        proceso = _PROCESO
    if proceso is not None and proceso.poll() is None:
        objetivo.append(proceso.pid)
    for pid in _pids_de_este_cdp(puerto):
        if pid not in objetivo:
            objetivo.append(pid)

    matados: list[int] = []
    for pid in objetivo:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=10)
            matados.append(pid)
        except Exception:
            pass

    if proceso is not None:
        try:
            proceso.wait(timeout=5)
        except Exception:
            pass

    if _en_cdp(puerto, tiempo=2):
        # Still listening: keep the state so we do not lose track of it.
        return ("Error: the CDP browser is still listening on port "
                f"{puerto} after closing attempt (PIDs: "
                f"{', '.join(map(str, matados)) or 'none'}). State kept.")

    with _LOCK:
        _PROCESO = None
        _PUERTO_ACTIVO = None
        _PERFIL_ACTIVO = None
        _NAVEGADOR_ACTIVO = None

    if not matados:
        return ("Background browser closed (nothing to kill: no CDP process "
                "of ours was found — the user's browsers were not touched).")
    return f"Background browser closed (PIDs {', '.join(map(str, matados))})."


def comando(texto: str) -> str:
    """Entry point of the 'brave_cdp' tool: parses 'command [arguments]'."""
    texto = str(texto or "").strip()
    if not texto:
        return ("Usage: brave_cdp ['open [brave|chrome|edge]' | 'navigate <url>' "
                "| 'play' | 'pause' | 'status' | 'click <css selector>' | "
                "'photo' | 'close']")
    cmd, _, resto = texto.partition(" ")
    cmd = cmd.lower().strip()
    resto = resto.strip()

    if cmd == "open":
        if not resto:
            return iniciar()
        if _normalizar_navegador(resto) is None:
            return (f"Error: browser '{resto}' not supported. "
                    "Use brave, chrome or edge.")
        return iniciar(resto)
    if cmd == "navigate":
        if not resto:
            return "Format error: brave_cdp navigate <url>"
        return navegar(resto)
    if cmd in ("play", "pause", "status", "photo", "close") and resto:
        return f"Format error: '{cmd}' takes no arguments."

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
    return (f"Unknown CDP command '{cmd}'. Commands: open [brave|chrome|edge], "
            "navigate <url>, play, pause, status, click <css selector>, "
            "photo, close.")
