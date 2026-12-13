# hnds.py - Hands/input control for Jass v2.5
# Opens/closes apps via real lookups (Start menu, registry, common folders, Store),
# plus typing, keys, window focus, and fullscreen helpers.

import os
import re
import subprocess
import time
from pathlib import Path

import config
from config import APPS, PROYECTOS_DIR


# ── Ejecución de PowerShell (una sola vía, sin ventana) ───────
def _decodificar_consola(datos: bytes) -> str:
    """Decodifica stdout/stderr probando codificaciones REALES de Windows.

    Antes se hacía utf-8 a secas pese al comentario sobre cp1252: en Windows
    en español los acentos salían como U+FFFD. Se prueba utf-8 (lo normal, si
    el preludio funcionó), luego cp1252 (ANSI: 'café' con 0xE9) y cp850 (OEM).
    """
    if not datos:
        return ""
    for codificacion in ("utf-8", "cp1252", "cp850"):
        try:
            return datos.decode(codificacion)
        except UnicodeDecodeError:
            continue
    return datos.decode("utf-8", errors="replace")


_PS_PRELUDE = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
               "$OutputEncoding=[System.Text.Encoding]::UTF8; ")


def _ps(comando: str, timeout: float = 15,
        cwd: Path | str | None = None) -> tuple[str, str, int]:
    """Ejecuta PowerShell SIN ventana: (stdout, stderr, código de salida).

    - -NonInteractive: jamás se queda esperando una pregunta en segundo plano.
    - Preludio UTF-8: los acentos vuelven bien; el decodificado tiene respaldo
      cp850/cp1252 si el comando cambia la codificación por su cuenta.
    - cwd: carpeta de trabajo (comando_powershell la fija en PROYECTOS_DIR).
    """
    r = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         _PS_PRELUDE + comando],
        capture_output=True, timeout=timeout,
        cwd=str(cwd) if cwd else None,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return (_decodificar_consola(r.stdout),
            _decodificar_consola(r.stderr),
            int(r.returncode))


def _start_windows(objetivo: str) -> None:
    """Lanza algo por el 'start' de cmd SIN shell=True: lista de argumentos,
    sin interpolar el objetivo dentro de una cadena de shell."""
    objetivo = str(objetivo or "").strip()
    if not objetivo:
        raise ValueError("empty start target")
    subprocess.Popen(
        ["cmd", "/c", "start", "", objetivo], close_fds=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _registrar(accion: str) -> None:
    """Apunta una acción de alto impacto en config.COMANDOS_LOG (nunca falla)."""
    try:
        config.COMANDOS_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(config.COMANDOS_LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {str(accion)[:1000]}\n")
    except Exception:
        pass


# Caché breve de búsquedas de Microsoft Store (Get-StartApps tarda ~1 s y en
# una secuencia de acciones se consultaba varias veces el mismo nombre).
_CACHE_STORE: dict[str, tuple[float, str | None]] = {}
_CACHE_STORE_TTL = 300.0


def _cache_store_leer(clave: str) -> tuple[str | None, bool]:
    dato = _CACHE_STORE.get(clave)
    if not dato:
        return None, False
    sello, valor = dato
    if time.time() - sello > _CACHE_STORE_TTL:
        _CACHE_STORE.pop(clave, None)
        return None, False
    return valor, True


def _cache_store_guardar(clave: str, valor: str | None) -> None:
    if len(_CACHE_STORE) > 50:
        _CACHE_STORE.clear()
    _CACHE_STORE[clave] = (time.time(), valor)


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
    Devuelve el AppID (se lanza con 'start shell:AppsFolder\\<AppID>').

    El nombre se reduce a [a-z0-9] ANTES de entrar en el script: no puede
    inyectar comillas ni código en el filtro de PowerShell. Resultado cacheado
    5 min (Get-StartApps es lento y se consultaba en cada resolución)."""
    n = re.sub(r"[^a-z0-9]", "", _nombre_limpio(nombre))
    if not n:
        return None
    cacheado, hay_cache = _cache_store_leer(n)
    if hay_cache:
        return cacheado
    ps = (
        "$a = Get-StartApps | Where-Object { ($_.Name -replace '[^a-zA-Z0-9]','') "
        f"-match '^{n}' }} | Select-Object -First 1; "
        "if ($a) { Write-Output $a.AppID }"
    )
    try:
        salida, _, _ = _ps(ps, timeout=10)
        appid = salida.strip() or None
    except Exception:
        appid = None
    _cache_store_guardar(n, appid)
    return appid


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
            _start_windows(f"shell:AppsFolder\\{resuelta['ruta']}")
        elif resuelta["tipo"] == "exe":
            subprocess.Popen([resuelta["ruta"]], close_fds=True)  # el .exe real
        else:  # "start" (App Paths clásico): se quita el 'start ' del comando
            objetivo = re.sub(r"^start\s+", "", resuelta["ruta"],
                              flags=re.I).strip()
            _start_windows(objetivo)
        _registrar(f"abrir_app({nombre})")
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
    """Cierra una app (taskkill sobre el nombre de proceso real).

    taskkill va por LISTA de argumentos (sin shell=True): el nombre del .exe
    no se interpola dentro de una cadena de comandos."""
    exe = str(_exe_proceso(nombre) or "")
    if not exe or '"' in exe or "\n" in exe:
        return f"Unknown app '{nombre}'."
    base = re.sub(r"[^a-z0-9]+", "", nombre)
    candidatos = [exe]
    if base and f"{base}.exe".lower() != exe.lower():
        candidatos.append(f"{base}.exe")
    try:
        cerrada = False
        ultimo_error = ""
        for proceso in candidatos:
            r = subprocess.run(
                ["taskkill", "/f", "/im", proceso],
                capture_output=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if r.returncode == 0:
                cerrada = True
                break
            crudo = r.stderr or b""
            ultimo_error = (_decodificar_consola(crudo)
                            if isinstance(crudo, bytes) else str(crudo)).strip()
        _registrar(f"cerrar_app({nombre}) -> {exe} "
                   f"({'cerrada' if cerrada else 'no estaba abierta'})")
        if cerrada:
            return f"Closed {nombre}."
        # taskkill 128 / "not found" = no estaba corriendo; otra cosa = un
        # problema real (permisos...). Antes se respondía "Closed" siempre,
        # aunque no se hubiera cerrado nada.
        bajo = ultimo_error.lower()
        if (not ultimo_error or "not found" in bajo or "no se" in bajo
                or "no existe" in bajo):
            return f"{nombre} wasn't running."
        return f"Couldn't close {nombre}: {ultimo_error[:200]}"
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
    (buscar_web es para que Jass LEA el resultado y lo resuma). Antes esto se
    intentaba con 'escribir' (teclado sintético), que en el Chromium del
    navegador no aterriza y lo hacía lento/frágil (incidente real, 10/10/26)."""
    q = str(consulta).strip().strip('"').strip("'")
    if not q:
        return "Format error: tell me what to search for."
    url = _busqueda_url(q)
    try:
        # ShellExecute directo: abre el navegador por defecto en un salto, sin
        # lanzar PowerShell para algo que Windows ya sabe hacer.
        os.startfile(url)
    except Exception as e:
        try:
            _start_windows(url)          # respaldo: 'start' por lista, sin shell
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
    # Sin rutas ni caracteres raros: el nombre del proceso se interpola en un
    # script de PowerShell, así que se reduce a lo que un .exe puede tener.
    proceso = re.sub(r"[^A-Za-z0-9._-]", "", Path(exe).stem)
    if not proceso:
        return None
    ps = (
        "$p = Get-Process -Name '" + proceso + "' -ErrorAction SilentlyContinue "
        "| Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1; "
        "if ($p) { Write-Output $p.MainWindowHandle }"
    )
    try:
        salida, _, _ = _ps(ps, timeout=10)
        handle = salida.strip()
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
    jugando AHORA: Jass no debe robarle el foco ni moverle el mouse —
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
    """Copia texto al portapapeles de Windows (PowerShell Set-Clipboard).

    El texto viaja por STDIN, no interpolado en el comando: comillas, saltos
    de línea o backticks ya no pueden romper (ni alterar) el script.
    """
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::InputEncoding=[Text.Encoding]::UTF8; "
             "$t=[Console]::In.ReadToEnd(); Set-Clipboard -Value $t"],
            input=str(texto).encode("utf-8"),
            capture_output=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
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

    Queda apuntado en config.COMANDOS_LOG (acciones de alto impacto) y su
    salida se decodifica con la codificación real de la consola.
    """
    if not comando or len(comando) > 500:
        return "Empty or too long command."
    _registrar(f"comando_powershell: {comando}")
    try:
        # cwd = PROYECTOS_DIR: las rutas relativas caen en la carpeta proyecto.
        salida, error, codigo = _ps(comando, timeout=60, cwd=PROYECTOS_DIR)
        salida, error = salida.strip(), error.strip()
        if salida:
            return f"Output: {salida[:300]}"
        if codigo != 0 and error:
            return f"Error: {error[:300]}"
        return "Command executed with no output."
    except subprocess.TimeoutExpired:
        return "The command timed out after 60 seconds."
    except Exception as e:
        return f"I couldn't run it: {e}"


# Nombres de dispositivo reservados por Windows: escribir en ellos no crea
# un archivo normal (CON/NUL apuntan a dispositivos), así que se rechazan.
_NOMBRES_RESERVADOS = {"con", "prn", "aux", "nul",
                       *(f"com{i}" for i in range(1, 10)),
                       *(f"lpt{i}" for i in range(1, 10))}


def guardar_archivo(argumento: str) -> str:
    """
    Creates a text file with content (UTF-8).
    Argument format: 'nombre_archivo.txt | content'.
    Relative names are saved in the project root (Proyectos.py).
    If the brain invents 'C:\\Proyectos.py\\...' (which doesn't exist), it is
    remapped to the real project root automatically.

    Endurecido (repaso 13/12/26): nunca escribe sobre una carpeta, ni en una
    ruta sin nombre de archivo, ni en un nombre reservado de Windows (CON, NUL,
    COM1...); expande '~', rechaza caracteres inválidos y avisa si sobrescribe.
    """
    if not argumento or "|" not in argumento:
        return ("Format error: use 'file_name.txt | content'. "
                "The '|' separates the file name from its content.")
    nombre, _, contenido = argumento.partition("|")
    nombre = nombre.strip().strip('"').strip("'")
    if not nombre:
        return "Format error: missing file name."
    ruta = Path(nombre).expanduser()
    bajo = str(ruta).lower()
    if "proyectos.py" in bajo and not ruta.exists():
        # Ruta inventada del tipo C:\Proyectos.py\archivo -> reencaminar al real
        resto = bajo.split("proyectos.py", 1)[1].strip("\\/")
        if not resto:
            # Antes quedaba ruta = PROYECTOS_DIR y write_text() reventaba con
            # IsADirectoryError; ahora se dice que falta el nombre del archivo.
            return ("Format error: missing file name (the path ended at "
                    "'Proyectos.py', so there is no file to write).")
        ruta = PROYECTOS_DIR / resto
    elif not ruta.is_absolute():
        ruta = PROYECTOS_DIR / ruta
    if str(ruta).endswith(("\\", "/")) or not ruta.name:
        return f"Error: '{ruta}' has no file name."
    if any(c in str(ruta) for c in ("\x00", "\n", "\r")):
        return "Error: the file name contains invalid characters."
    if ruta.stem.lower() in _NOMBRES_RESERVADOS:
        return (f"Error: '{ruta.name}' is a reserved Windows device name; "
                "choose another file name.")
    if ruta.exists() and ruta.is_dir():
        return f"Error: '{ruta}' is a directory, not a file."
    existia = ruta.exists()
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(contenido.strip(), encoding="utf-8")
    except Exception as e:
        return f"Couldn't save {ruta}: {e}"
    _registrar(f"guardar_archivo: {ruta} "
               f"({'sobrescrito' if existia else 'nuevo'})")
    return f"{'Overwrote' if existia else 'Saved'} file: {ruta}"


if __name__ == "__main__":
    print(abrir_app("notepad"))
    time.sleep(1.5)
    print(cerrar_app("notepad"))