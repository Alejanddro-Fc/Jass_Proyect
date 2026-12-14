# eyes.py - Vision/screen capture for Jass v2.5
# Captures the screen with mss (Pillow ImageGrab as fallback), resizes and
# compresses to JPEG in memory to keep the API payload small.

import base64
import ctypes
import io
import time
from pathlib import Path

from PIL import Image
from config import VISOR_ANCHO_MAX, VISOR_QUALITY


class OjosError(RuntimeError):
    """No se pudo capturar o guardar la pantalla (mss y respaldo fallaron)."""


# ── DPI ────────────────────────────────────────────────────────────────
def _activar_dpi_awareness() -> None:
    """Windows: que la captura y GetSystemMetrics hablen en píxeles FÍSICOS.

    mss lo activa al crear su instancia, pero escala_monitor() puede llamarse
    antes de la primera captura. Sin esto, con escalado de Windows (125 %,
    150 %) el factor mezclaría píxeles lógicos con físicos y los clics por
    visión caerían desviados. Es idempotente (si ya está activo, no pasa nada).
    """
    try:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)   # per-monitor
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()        # Windows 7/8
    except Exception:
        pass


_activar_dpi_awareness()


# ── Monitores ──────────────────────────────────────────────────────────
def _abrir_mss():
    """Instancia de mss válida en versiones nuevas (MSS) y viejas (mss()):
    desde mss 10.2, mss.mss() está deprecado a favor de mss.MSS."""
    import mss
    clase = getattr(mss, "MSS", None)
    return clase() if clase is not None else mss.mss()


def _elegir_monitor(monitores, monitor=None) -> dict:
    """Elige la región a capturar.

    monitor=None  -> monitor PRIMARIO (el que tiene su origen en 0,0).
    monitor="todo"|"all"|0 -> escritorio virtual completo (todos los monitores).
    monitor=N (>=1) -> ese monitor de la lista de mss.
    """
    if monitor in ("todo", "all", 0):
        return monitores[0]
    if isinstance(monitor, int) and monitor >= 1:
        if monitor >= len(monitores):
            raise ValueError(f"monitor {monitor} no existe; hay "
                             f"{len(monitores) - 1} monitor(es).")
        return monitores[monitor]
    # Primary: el único monitor cuyo origen es (0,0). No se confía en que sea
    # monitors[1] (el orden de EnumDisplayMonitors no lo garantiza).
    for m in monitores[1:]:
        if m["left"] == 0 and m["top"] == 0:
            return m
    return monitores[1] if len(monitores) > 1 else monitores[0]


def _region_nativa(monitor=None) -> tuple[int, int]:
    """(ancho, alto) nativos de la región que captura `capturar(monitor=...)`."""
    try:
        with _abrir_mss() as sct:
            m = _elegir_monitor(sct.monitors, monitor)
            return int(m["width"]), int(m["height"])
    except Exception:
        try:
            return (int(ctypes.windll.user32.GetSystemMetrics(0)),
                    int(ctypes.windll.user32.GetSystemMetrics(1)))
        except Exception:
            return 0, 0


def ancho_nativo(monitor=None) -> int:
    """Ancho del monitor (primario por defecto) en píxeles físicos."""
    return _region_nativa(monitor)[0]


def alto_nativo(monitor=None) -> int:
    """Alto del monitor (primario por defecto) en píxeles físicos."""
    return _region_nativa(monitor)[1]


# ── Validación de parámetros ───────────────────────────────────────────
def _validar_ancho(ancho_max) -> int:
    """ancho_max explícito: None = config; 0 o negativo es un ERROR, no un
    'sin tope' (antes `or VISOR_ANCHO_MAX` lo confundía con no especificado)."""
    if ancho_max is None:
        return int(VISOR_ANCHO_MAX)
    valor = int(ancho_max)
    if valor < 16:
        raise ValueError(f"ancho_max={ancho_max} no es válido: usa >= 16 píxeles "
                         f"(None = {VISOR_ANCHO_MAX} de config).")
    return valor


def _validar_quality(quality) -> int:
    """quality explícita: None = config; 0 es válido en JPEG (mínima calidad)."""
    if quality is None:
        return int(VISOR_QUALITY)
    valor = int(quality)
    if not 0 <= valor <= 100:
        raise ValueError(f"quality={quality} fuera de rango: 0..100 (JPEG).")
    return valor


# ── Captura ────────────────────────────────────────────────────────────
def _capturar_con_mss(monitor=None) -> Image.Image:
    with _abrir_mss() as sct:   # import tardío dentro del helper
        region = _elegir_monitor(sct.monitors, monitor)
        raw = sct.grab(region)
    return Image.frombytes("RGB", raw.size, raw.rgb)


def _capturar_con_pillow(monitor=None) -> Image.Image:
    """Respaldo si mss no está o falla (p. ej. driver/escritorio remoto)."""
    from PIL import ImageGrab
    if monitor in ("todo", "all", 0):
        return ImageGrab.grab(all_screens=True).convert("RGB")
    return ImageGrab.grab().convert("RGB")


def capturar(ruta_guardar: str = None, ancho_max: int = None,
             quality: int = None, monitor=None) -> str:
    """
    Captura la pantalla, la reduce a ancho_max y la devuelve como JPEG base64
    (lista para el cerebro).

    - monitor: None = monitor primario (por defecto); "todo"/"all"/0 =
      escritorio virtual completo; N >= 1 = ese monitor.
    - Si pasas ruta_guardar, se crean sus carpetas y se escriben en disco los
      MISMOS bytes que se envían al modelo (una sola codificación JPEG).
    - Lanza OjosError si ni mss ni el respaldo de Pillow pueden capturar.
    """
    ancho_max = _validar_ancho(ancho_max)
    quality = _validar_quality(quality)

    t0 = time.time()
    try:
        img = _capturar_con_mss(monitor)
    except Exception as e_mss:
        try:
            img = _capturar_con_pillow(monitor)
            print(f"[Server] mss failed ({e_mss}); captured with Pillow ImageGrab.")
        except Exception as e_pil:
            raise OjosError(f"No pude capturar la pantalla: mss: {e_mss} | "
                            f"Pillow: {e_pil}") from e_pil

    # Reducir si es más ancha que el tope (menos bytes = respuesta más rápida)
    if img.width > ancho_max:
        alto = max(1, round(img.height * (ancho_max / img.width)))
        img = img.resize((ancho_max, alto), Image.LANCZOS)

    # Convertir a JPEG en memoria (una sola vez)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    datos = buf.getvalue()
    b64 = base64.b64encode(datos).decode("ascii")

    if ruta_guardar:
        destino = Path(str(ruta_guardar)).expanduser()
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(datos)   # idéntico a lo enviado, sin re-codificar
        except OSError as e:
            raise OjosError(f"No pude guardar la captura en {destino}: {e}") from e
        print(f"[Server] Saved: {destino}")

    print(f"[Server] Capture in {(time.time()-t0)*1000:.0f} ms, "
          f"{len(b64)//1024} KB (b64).")
    return b64


def ver_pantalla(cerebro, pregunta: str, system: str = "") -> str:
    """
    Toma una captura y se la da al cerebro con visión para que responda
    tu pregunta (ej: "¿qué hay en la pantalla?").
    """
    b64 = capturar()
    return cerebro.ver(pregunta, b64, system)


def escala_monitor(monitor=None, ancho_max: int = None) -> float:
    """Factor para convertir coordenadas de la captura REDUCIDA a píxeles
    nativos de la MISMA región (por defecto, el monitor primario).

    Se calcula con el ancho nativo real de la región y el ancho con el que se
    envió la imagen: si no hubo reducción (monitor más angosto que el tope),
    devuelve 1.0. Antes mezclaba el escritorio virtual con GetSystemMetrics(0)
    y con el tope, lo que desviaba los clics con varios monitores.
    """
    nativo = _region_nativa(monitor)[0]
    tope = int(VISOR_ANCHO_MAX) if ancho_max is None else int(ancho_max)
    if nativo <= 0 or tope <= 0:
        return 1.0
    return nativo / min(nativo, tope)


if __name__ == "__main__":
    b64 = capturar()
    print(f"[Server] Capture ready: {len(b64)//1024} KB in base64.")
    print(f"[Server] Primary monitor: {_region_nativa()} | factor: {escala_monitor():.3f}")
