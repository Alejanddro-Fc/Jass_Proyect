# manos.py - Las manos de Jarvis v1
# Abrir/cerrar apps: buscar REAL (menú inicio + registro + carpetas típicas +
# apps de la Store), SIN adivinar paths (ronda 8: antes fallaba Spotify).
# También trae control fino: teclear, teclas, foco de ventana y fullscreen.

import os
import re
import subprocess
import time
from pathlib import Path

import config
from config import APPS, PROYECTOS_DIR


# ── Búsqueda real de aplicaciones (ronda 8) ───────────────────
# Orden de búsqueda: 1) menú Inicio (.lnk)  2) registro App Paths
# 3) carpetas de instalación típicas  4) apps de la Store (Get-StartApps)
# 5) último recurso: mapa APPS conocido. Devuelve SIEMPRE algo real.

def _nombre_limpio(nombre: str) -> str:
    """Normaliza un nombre para comparar ('Spotify!' -> 'spotify')."""
    return re.sub(r"[^a-z0-9]+", "", nombre.strip().lower())


def _buscar_lnk(nombre: str) -> str | None:
    """Busca un acceso directo (.lnk) en el menú Inicio que coincida con el
    nombre y devuelve su ruta. Con os.startfile() ese lnk lanza la app
    (sirve también para apps de la Store, que no tienen .exe accesible)."""
    carpetas = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
    ]
    n = _nombre_limpio(nombre)
    mejores = []
    for carpeta in carpetas:
        if not carpeta.exists():
            continue
        try:
            for lnk in carpeta.rglob("*.lnk"):
                base = _nombre_limpio(lnk.stem)
                if base == n:                       # coincidencia exacta
                    return str(lnk)
                if n in base or base in n:          # coincidencia parcial
                    mejores.append(lnk)
        except OSError:
            continue
    if mejores:
        # El más corto suele ser el más exacto ("Spotify" > "Spotify - Uninstall")
        mejores.sort(key=lambda p: len(p.stem))
        return str(mejores[0])
    return None


def _buscar_registry(nombre: str) -> str | None:
    """Consulta el registro de Windows (App Paths): la fuente que usa el
    comando 'start' de Windows. Sin dependencias (winreg es de la stdlib)."""
    try:
        import winreg
    except ImportError:
        return None
    exe = f"{_nombre_limpio(nombre)}.exe"
    bases = [
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths",
        r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths",
    ]
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for base in bases:
            try:
                with winreg.OpenKey(hive, base + "\\" + exe) as k:
                    valor, _ = winreg.QueryValueEx(k, None)
                if valor and Path(valor).exists():
                    return str(Path(valor))
            except OSError:
                continue
    return None


def _buscar_carpetas(nombre: str) -> str | None:
    """Revisa las carpetas de instalación típicas de Windows/Linux de apps
    (Electron/Microsoft Store style: %LOCALAPPDATA%\\Programs\\Spotify\\...)."""
    n = _nombre_limpio(nombre)
    envs = (
        "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
        "ProgramW6432", "APPDATA",
    )
    bases: list[Path] = []
    for v in envs:
        if os.environ.get(v):
            p = Path(os.environ[v])
            bases.append(p)
            if v == "LOCALAPPDATA":
                bases.append(p / "Programs")
    vistas = (n, nombre.strip().lower(),  # "spotify", "Spotify", "spotify"
              nombre.strip().title())
    for base in bases:
        if not base.is_dir():
            continue
        for vista in set(vistas):
            candidato = base / vista / f"{vista}.exe"
            if candidato.exists():
                return str(candidato)
        # barrido superficial (1 nivel) por si el nombre no coincide con la carpeta
        try:
            for carpeta in base.iterdir():
                if not carpeta.is_dir():
                    continue
                if _nombre_limpio(carpeta.name) == n:
                    for exe in carpeta.iterdir():
                        if exe.suffix.lower() == ".exe" and exe.stem.lower() == n:
                            return str(exe)
        except OSError:
            continue
    return None


def _buscar_store(nombre: str) -> str | None:
    """Busca apps instaladas como paquete (Microsoft Store) con Get-StartApps.
    Devuelve el AppID (se lanza con 'start shell:AppsFolder\\<AppID>')."""
    n = re.escape(_nombre_limpio(nombre))
    ps = (
        "$a = Get-StartApps | Where-Object { ($_.Name -replace '[^a-zA-Z0-9]','') "
        f"-match '^{n}' }} | Select-Object -First 1; "
        "if ($a) { Write-Output $a.AppID }"
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=20,
            encoding="utf-8", errors="replace",
        )
        appid = (r.stdout or "").strip()
        return appid or None
    except Exception:
        return None


def _resolver_app(nombre: str) -> dict | None:
    """
    Devuelve un dict con la app RESUELTA de verdad:
      {"tipo": "lnk"|"exe"|"store"|"start", "ruta": ..., "exe": ...}
    tipo "start" = lanzar con 'start <nombre>' (App Paths, clásico conocido).
    None si no hay forma de encontrarla.
    """
    limpio = nombre.strip().lower()

    # 0) Mapa de apps conocidas: guarda el comando 'start X' para las que
    #    ya funcionaban (notepad, brave, calc...) y el .exe para cerrar.
    entrada = APPS.get(limpio)
    if not entrada:
        for clave, cmd in APPS.items():
            if clave in limpio or limpio in clave:
                entrada = cmd
                break
    comando_start = entrada[0] if entrada else None
    exe_conocido = entrada[1] if entrada else None

    # 1) Menú Inicio: la fuente más confiable (Spotify, Discord, etc.)
    lnk = _buscar_lnk(limpio)
    if lnk:
        return {"tipo": "lnk", "ruta": lnk, "exe": exe_conocido}

    # 2) Registro App Paths: el .exe real
    exe = _buscar_registry(limpio)
    if exe:
        return {"tipo": "exe", "ruta": exe, "exe": Path(exe).name}

    # 3) Carpetas típicas de instalación
    exe = _buscar_carpetas(limpio)
    if exe:
        return {"tipo": "exe", "ruta": exe, "exe": Path(exe).name}

    # 4) Store (UWP/MSIX): aplicaciones sin .exe accesible
    appid = _buscar_store(limpio)
    if appid:
        return {"tipo": "store", "ruta": appid, "exe": exe_conocido}

    # 5) Último recurso: el comando 'start' clásico (App Paths nativo de Windows)
    if comando_start:
        return {"tipo": "start", "ruta": comando_start, "exe": exe_conocido}

    return None


def abrir_app(nombre: str) -> str:
    """Abre una app: busca su acceso directo/ejecutable de verdad, sin
    adivinar rutas. Devuelve un mensaje de resultado."""
    nombre = nombre.strip().lower()
    resuelta = _resolver_app(nombre)
    if not resuelta:
        disponibles = ", ".join(sorted(APPS.keys()))
        return (f"Unknown app '{nombre}'. I know: {disponibles}, or try the "
                "real app name (e.g. 'krita').")

    try:
        if resuelta["tipo"] == "lnk":
            os.startfile(resuelta["ruta"])                       # lanza el .lnk
        elif resuelta["tipo"] == "store":
            subprocess.Popen(f"start shell:AppsFolder\\{resuelta['ruta']}",
                             shell=True, close_fds=True)
        elif resuelta["tipo"] == "exe":
            subprocess.Popen([resuelta["ruta"]], close_fds=True)  # el .exe real
        else:  # "start" (App Paths clásico)
            subprocess.Popen(resuelta["ruta"], shell=True, close_fds=True)
        return f"Opened {nombre}."
    except Exception as e:
        return f"Couldn't open {nombre}: {e}"


def _exe_proceso(nombre: str) -> str | None:
    """Nombre del proceso (.exe) para una app, para foco/cierre."""
    n = nombre.strip().lower()
    entrada = APPS.get(n)
    if not entrada:
        for clave, cmd in APPS.items():
            if clave in n or n in clave:
                entrada = cmd
                break
    if entrada and entrada[1]:
        return entrada[1]
    resuelta = _resolver_app(n)
    if resuelta and resuelta.get("exe"):
        return resuelta["exe"]
    base = re.sub(r"[^a-z0-9]+", "", n)
    if base:
        return f"{base}.exe"
    return None


def cerrar_app(nombre: str) -> str:
    """Cierra una app (taskkill sobre el nombre de proceso real)."""
    exe = _exe_proceso(nombre)
    if not exe:
        return f"Unknown app '{nombre}'."
    try:
        r = subprocess.run(
            f'taskkill /f /im "{exe}"', shell=True,
            capture_output=True, timeout=10,
        )
        # Si el .exe no matchea (apps Store con proceso distinto), prueba el nombre
        if r.returncode != 0:
            base = re.sub(r"[^a-z0-9]+", "", nombre)
            subprocess.run(f'taskkill /f /im "{base}.exe"', shell=True,
                           capture_output=True, timeout=10)
        return f"Closed {nombre}."
    except Exception as e:
        return f"Couldn't close {nombre}: {e}"


def _spotify_uri(consulta: str) -> str:
    """Ronda 11: construye el deep link de búsqueda de Spotify
    ('spotify:search:<consulta>'). Se mantiene pura (sin efectos) para los
    tests; la consulta se URL-encodea y se le quitan comillas envolventes."""
    from urllib.parse import quote
    q = str(consulta).strip().strip('"').strip("'")
    return "spotify:search:" + quote(q)


def _busqueda_url(consulta: str) -> str:
    """Ronda 25 (11/10/26): construye la URL de resultados de búsqueda para el
    buscador configurado (config.BUSCADOR_URL, con {q}). Se mantiene PURA (sin
    efectos) para poder testearla sin abrir nada. La consulta se codifica con
    quote_plus (espacios -> '+' y caracteres raros escapados)."""
    from urllib.parse import quote_plus
    q = str(consulta).strip().strip('"').strip("'")
    return config.BUSCADOR_URL.format(q=quote_plus(q))


def abrir_busqueda(consulta: str) -> str:
    """Ronda 25 (11/10/26): abre el navegador DIRECTAMENTE en la página de
    resultados, con PowerShell (Start-Process), SIN scrapear y SIN teclear nada
    — es el camino RÁPIDO para cuando el jefe quiere VER la búsqueda en pantalla
    (buscar_web es para que Jarvis LEA el resultado y lo resuma). Antes esto se
    intentaba con 'escribir' (teclado sintético), que en el Chromium del
    navegador no aterriza y lo hacía lento/frágil (incidente real, 10/10/26)."""
    q = str(consulta).strip().strip('"').strip("'")
    if not q:
        return "Format error: tell me what to search for."
    url = _busqueda_url(q)
    try:
        # CREATE_NO_WINDOW: sin consola parpadeando. Start-Process usa el
        # navegador por defecto (ShellExecute) — un solo salto, rápido.
        subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", f"Start-Process '{url}'"],
            close_fds=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as e:
        # Respaldo: abrir con el shell directo (mismo ShellExecute, sin python-ps)
        try:
            os.startfile(url)
        except Exception:
            return f"Couldn't open the search: {e}"
    return f"Opened the browser on the search results for '{q}'."


def spotify_buscar(consulta: str) -> str:
    """Ronda 11 (20/09/26): abre Spotify DIRECTAMENTE en la búsqueda de algo
    usando un deep link ('spotify:search:...') en vez del teclado sintético —
    el input sintético (teclear/clipboard/clic) NO aterriza en el Chromium de
    Spotify, así que la búsqueda con 'escribir' siempre fallaba. El deep link
    le dice a Windows 'abre Spotify y busca X': cero teclas. Si Spotify no
    está abierto, el esquema de URI lo lanza solo (es de instancia única, así
    que si ya está, se limita a cambiar a la vista de búsqueda)."""
    q = str(consulta).strip().strip('"').strip("'")
    if not q:
        return "Format error: give me the artist or song to search in Spotify."
    uri = _spotify_uri(consulta)
    try:
        os.startfile(uri)          # ShellExecute maneja el esquema spotify:
    except Exception as e:
        return f"Couldn't open Spotify deep link: {e}"
    time.sleep(3.0)                # dar tiempo a que cargue los resultados
    return f"Opened Spotify searching for '{q}' (deep link)."


# ── Foco de ventana + fullscreen (ronda 8) ─────────────────────
# El problema de antes: 'win+up' MAXIMIZABA la ventana equivocada (o ninguna).
# Ahora: 1) se localiza la ventana de la app por proceso, 2) se trae al frente,
# 3) se le cambia el estado. Sin dependencias nuevas (ctypes de la stdlib).

import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32
SW_RESTORE, SW_MAXIMIZE = 9, 3


def ver_ventanas() -> str:
    """Ronda 17: enumera las ventanas VISIBLES con título (y sus flags:
    [ACTIVE] = la del foco, [FULLSCREEN] = cubre el monitor sin barra de
    título, o sea un juego). Le da al cerebro un 'vistazo' del estado real:
    qué está abierto, qué está en primer plano, si el boss está jugando."""
    resultado = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_int,
                                     ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        titulo = buf.value.strip()
        if not titulo:
            return True
        try:
            full = _cubre_monitor(hwnd) and _sin_barra_titulo(hwnd)
        except Exception:
            full = False
        activa = user32.GetForegroundWindow() == hwnd
        resultado.append(
            f"- '{titulo}'" + (" [ACTIVE]" if activa else "")
            + (" [FULLSCREEN]" if full else "")
        )
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception as e:
        return f"Error enumerating windows: {e}"
    if not resultado:
        return "No visible windows with titles found."
    return "Open windows:\n" + "\n".join(resultado[:25])


def _main_window_handle(nombre: str) -> int | None:
    """Handle de la ventana principal (visible) de la app, o None si no está
    abierta. Usa Get-Process / MainWindowHandle (rápido y confiable)."""
    exe = _exe_proceso(nombre)
    if not exe:
        return None
    proceso = Path(exe).stem
    ps = (
        "$p = Get-Process -Name '" + proceso + "' -ErrorAction SilentlyContinue "
        "| Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1; "
        "if ($p) { Write-Output $p.MainWindowHandle }"
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=15,
            encoding="utf-8", errors="replace",
        )
        handle = (r.stdout or "").strip()
        return int(handle) if handle else None
    except Exception:
        return None


def _traer_al_frente(handle: int, restaurar: bool = True) -> None:
    """Restaura (si está minimizada) y pone la ventana al frente.
    Truco del ALT: Windows bloquea el cambio de foco si el proceso que
    pide el foco no es el foreground — una tecla ALT falsa lo desbloquea.
    (Sin esto, teclas como F11 se iban a la consola, no a la app.)
    Ronda 11 (20/09/26): `restaurar=False` salta el ShowWindow(SW_RESTORE)
    — restaurar DES-MAXIMIZA la ventana y rompía el fullscreen recién
    aplicado (notepad volvía a sus bounds originales tras cubrir el
    monitor)."""
    if restaurar:
        user32.ShowWindow(handle, SW_RESTORE)
        time.sleep(0.15)
    user32.keybd_event(0x12, 0, 0, 0)            # ALT down (desbloquea foco)
    user32.SetForegroundWindow(handle)
    user32.BringWindowToTop(handle)
    user32.keybd_event(0x12, 0, 2, 0)            # ALT up
    time.sleep(0.3)


# Constantes Win32 para el fullscreen por estilos (sin dependencias)
GWL_STYLE = -16
WS_CAPTION = 0x00C00000       # barra de título
WS_THICKFRAME = 0x00040000    # bordes redimensionables
HWND_TOP = 0                  # z-order: al frente
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SM_CXSCREEN, SM_CYSCREEN = 0, 1


def _rect_ventana(handle: int) -> tuple:
    """(izq, sup, der, inf) de la ventana."""
    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
    rect = RECT()
    user32.GetWindowRect(handle, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def _cubre_monitor(handle: int) -> bool:
    """¿La ventana cubre TODA la pantalla (fullscreen real o casi)?"""
    x1, y1, x2, y2 = _rect_ventana(handle)
    ancho_m = user32.GetSystemMetrics(SM_CXSCREEN)
    alto_m = user32.GetSystemMetrics(SM_CYSCREEN)
    return (x2 - x1) >= ancho_m - 2 and (y2 - y1) >= alto_m - 2


def _sin_barra_titulo(handle: int) -> bool:
    """¿La ventana NO tiene barra de título de Windows (fullscreen REAL)?
    True = el estilo no incluye WS_CAPTION (sin botones minimizar/maximizar/
    cerrar). Distingue fullscreen de maximizado: una ventana maximizada
    también cubre el monitor pero CONSERVA su barra de título."""
    estilo = user32.GetWindowLongW(handle, GWL_STYLE)
    return not (estilo & WS_CAPTION)


def en_juego() -> bool:
    """Ronda 16 (Fase C-lite): ¿la ventana ACTIVA es un juego a pantalla
    completa sin barra de título de Windows? Si es True, el usuario está
    jugando AHORA: Jarvis no debe robarle el foco ni moverle el mouse —
    la regla dinámica del system prompt depende de esto."""
    try:
        h = user32.GetForegroundWindow()
        if not h:
            return False
        if not _cubre_monitor(h):
            return False
        return _sin_barra_titulo(h)
    except Exception:
        return False


def fullscreen(nombre: str) -> str:
    """VERDADERO fullscreen, por DOS vías: primero F11 (browsers y apps con
    atajo); si tras F11 la ventana cubre el monitor PERO SIGUE TENIENDO barra
    de título (ronda 8.2: F11 sin foco; ronda 9.1: F11 ignorado por la app,
    p.ej. Spotify), aplica WIN32 PURO: le quita la barra de título y la
    estira a la resolución completa de la pantalla — el método de los
    reproductores, que funciona en CUALQUIER app sin depender de su atajo.
    El éxito se mide por GEOMETRÍA + ESTILO: cubrir el monitor no basta
    (una maximizada lo cubre), la barra de título debe haber desaparecido.
    Ronda 9: si la app no está abierta (sin ventana visible), la ABRE él
    mismo y espera — no depende de que el cerebro haya hecho el paso previo."""
    try:
        import pyautogui
    except ImportError:
        return "pyautogui isn't installed."

    handle = _main_window_handle(nombre)
    if not handle:
        abrir_app(nombre)
        time.sleep(8.0)
        handle = _main_window_handle(nombre)
    if not handle:
        return f"{nombre} has no visible window (couldn't open it)."

    _traer_al_frente(handle)
    user32.ShowWindow(handle, SW_MAXIMIZE)
    time.sleep(0.4)

    # Vía 1: F11 (browsers, muchos reproductores). Éxito SOLO si además de
    # cubrir la pantalla la barra de título desapareció (si no, está
    # maximizada con título y ESO no es fullscreen).
    pyautogui.hotkey("f11")
    time.sleep(0.8)
    if _cubre_monitor(handle) and _sin_barra_titulo(handle):
        _traer_al_frente(handle, restaurar=False)   # el atajo pudo robar el foco: devolverlo
        return f"Switched {nombre} to fullscreen (F11)."

    # Vía 2: fullscreen real por estilos (sin barra de título)
    # Ronda 9.1 (descubierto con Spotify): NO se quita WS_THICKFRAME — quitar
    # el borde redimensionable hace que Windows RESTAURE la ventana a sus
    # bounds guardados (Spotify volvía a (0,129,1366,768) y "escapaba" del
    # fullscreen). Quitando SOLO WS_CAPTION, una ventana MAXIMIZADA sigue
    # maximizada (cubre el monitor) pero SIN barra de título = true
    # fullscreen, estable. Se fuerza el rect completo por si no está
    # maximizada (browsers sin F11, etc.).
    estilo = user32.GetWindowLongW(handle, GWL_STYLE)
    user32.SetWindowLongW(handle, GWL_STYLE,
                          estilo & ~WS_CAPTION)          # solo captión, keep frame
    for intento in range(2):
        user32.SetWindowPos(
            handle, HWND_TOP, 0, 0,
            user32.GetSystemMetrics(SM_CXSCREEN), user32.GetSystemMetrics(SM_CYSCREEN),
            SWP_FRAMECHANGED | SWP_SHOWWINDOW,
        )
        time.sleep(0.8 if intento == 0 else 1.2)
        if _cubre_monitor(handle) and _sin_barra_titulo(handle):
            break
    # Los cambios de estilo ROMPEN el foco de teclado — la ventana deja de ser
    # foreground y las teclas siguientes (ctrl+l, escribir) se irían a otra
    # parte. Reaplicar el foco SIEMPRE (no solo si cubre) — pero SIN restaurar
    # (restaurar des-maximiza y destruye el fullscreen, Ronda 11).
    _traer_al_frente(handle, restaurar=False)
    if _cubre_monitor(handle) and _sin_barra_titulo(handle):
        return f"Switched {nombre} to fullscreen (windowless)."
    return (f"Applied fullscreen attempt to {nombre}, but its window still "
            "doesn't cover the screen without a title bar — check it visually.")


def foco_ventana(nombre: str) -> str:
    """Trae la ventana de la app al frente (la activa)."""
    handle = _main_window_handle(nombre)
    if not handle:
        return f"{nombre} doesn't seem to be open."
    _traer_al_frente(handle)
    return f"Focused {nombre}'s window."


def maximizar_ventana(nombre: str) -> str:
    """Trae al frente y MAXIMIZA la ventana de la app (llena la pantalla pero
    conserva la barra de título)."""
    handle = _main_window_handle(nombre)
    if not handle:
        return f"{nombre} doesn't seem to be open."
    _traer_al_frente(handle)
    user32.ShowWindow(handle, SW_MAXIMIZE)
    return f"Maximized {nombre}'s window."


# ── Control fino (opcional, para órdenes específicas) ──────────

def clic_pos(argumento: str) -> str:
    """Clic izquierdo del ratón en coordenadas de la PANTALLA NATIVA.
    Argument format: 'x,y' (separado por coma)."""
    try:
        x = float(str(argumento).split(",")[0].strip())
        y = float(str(argumento).split(",")[1].strip())
    except (ValueError, IndexError):
        return "Format error: use 'x,y' (e.g. '960,540')."
    try:
        import pyautogui
    except ImportError:
        return "pyautogui isn't installed."
    pyautogui.click(int(x), int(y))
    return f"Clicked at ({int(x)},{int(y)})."


def _copiar_al_portapapeles(texto: str) -> bool:
    """Copia texto al portapapeles de Windows (PowerShell Set-Clipboard,
    sin dependencias). Devuelve True si pudo."""
    try:
        esc = texto.replace("'", "''")
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"Set-Clipboard -Value '{esc}'"],
            capture_output=True, timeout=10,
        )
        return r.returncode == 0
    except Exception:
        return False


def escribir(texto: str) -> str:
    """Escribe texto en la ventana enfocada.
    Ronda 9.1: primero copia el texto al portapapeles y lo PEGA (Ctrl+V) —
    el pegado es determinista en apps Chromium (Spotify), donde el tecleo
    sintético de pyautogui a veces no aterriza. Si el pegado falla, usa el
    tecleo clásico como fallback."""
    try:
        import pyautogui
    except ImportError:
        return "pyautogui isn't installed."
    texto = str(texto)
    if texto and _copiar_al_portapapeles(texto):
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.3)
        return f"I typed: {texto[:40]}"
    pyautogui.write(texto, interval=0.02)
    return f"I typed (fallback): {texto[:40]}"


def presionar(tecla: str) -> str:
    """Presiona una tecla o combo ('enter', 'ctrl+s', 'win+d'...)."""
    try:
        import pyautogui
    except ImportError:
        return "pyautogui isn't installed."
    if "+" in tecla:
        partes = [t.strip().lower() for t in tecla.split("+")]
        pyautogui.hotkey(*partes)
        return f"Pressed {tecla}."
    pyautogui.press(tecla.strip().lower())
    return f"Pressed {tecla}."


def comando_powershell(comando: str) -> str:
    """
    REAL COMMAND EXECUTION ON YOUR PC.
    Runs in the project root (Proyectos.py), so relative paths work there.
    Useful for system tasks (now with full file/permission control).
    """
    if not comando or len(comando) > 500:
        return "Empty or too long command."
    try:
        # text=False + manual decode: tolerates PowerShell's cp1252 output
        # (Spanish Windows) without breaking on odd characters.
        # cwd = PROYECTOS_DIR: relative paths land in the project folder.
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", comando],
            capture_output=True, timeout=60, cwd=str(PROYECTOS_DIR),
        )
        salida = (r.stdout or b"").decode("utf-8", errors="replace").strip()
        error = (r.stderr or b"").decode("utf-8", errors="replace").strip()
        if salida:
            return f"Output: {salida[:300]}"
        if r.returncode != 0 and error:
            return f"Error: {error[:300]}"
        return "Command executed with no output."
    except subprocess.TimeoutExpired:
        return "The command timed out after 60 seconds."
    except Exception as e:
        return f"I couldn't run it: {e}"


def guardar_archivo(argumento: str) -> str:
    """
    Creates a text file with content (UTF-8).
    Argument format: 'nombre_archivo.txt | content'.
    Relative names are saved in the project root (Proyectos.py).
    If the brain invents 'C:\\Proyectos.py\\...' (which doesn't exist), it is
    remapped to the real project root automatically.
    """
    if not argumento or "|" not in argumento:
        return ("Format error: use 'file_name.txt | content'. "
                "The '|' separates the file name from its content.")
    nombre, _, contenido = argumento.partition("|")
    nombre = nombre.strip().strip('"').strip("'")
    if not nombre:
        return "Format error: missing file name."
    ruta = Path(nombre)
    bajo = str(ruta).lower()
    if "proyectos.py" in bajo and not ruta.exists():
        # Ruta inventada del tipo C:\Proyectos.py\archivo -> reencaminar al real
        resto = bajo.split("proyectos.py", 1)[1].strip("\\/")
        ruta = PROYECTOS_DIR / resto if resto else PROYECTOS_DIR
    elif not ruta.is_absolute():
        ruta = PROYECTOS_DIR / ruta
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(contenido.strip(), encoding="utf-8")
    except Exception as e:
        return f"Couldn't save {ruta}: {e}"
    return f"Saved file: {ruta}"


if __name__ == "__main__":
    print(abrir_app("notepad"))
    time.sleep(1.5)
    print(cerrar_app("notepad"))