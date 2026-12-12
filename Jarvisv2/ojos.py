# ojos.py - Los ojos de Jarvis v1
# Captura de pantalla con mss (rápido) + REDUCCIÓN de imagen antes de enviarla.
# Tu crítica era correcta: el cuello de botella era la API, no la captura.
# Aquí se reduce el peso de la imagen y se hace selectivo lo que se manda.

import io
import time
from PIL import Image
from config import VISOR_ANCHO_MAX, VISOR_QUALITY


def capturar(ruta_guardar: str = None, ancho_max: int = None, quality: int = None) -> str:
    """
    Captura la pantalla completa, la reduce a ancho_max y la devuelve
    como imagen JPEG base64 (lista para el cerebro).
    Si pasas ruta_guardar, además la guarda en disco.
    """
    ancho_max = ancho_max or VISOR_ANCHO_MAX
    quality = quality or VISOR_QUALITY

    import mss  # import tardío: solo pesa cuando se usa

    t0 = time.time()
    with mss.mss() as sct:
        # Captura todo el monitor principal
        monitor = sct.monitors[0]
        raw = sct.grab(monitor)

    img = Image.frombytes("RGB", raw.size, raw.rgb)

    # Reducir si es más ancha que el tope (menos bytes = respuesta más rápida)
    if img.width > ancho_max:
        alto = int(img.height * (ancho_max / img.width))
        img = img.resize((ancho_max, alto), Image.LANCZOS)

    # Convertir a JPEG en memoria
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    import base64
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    if ruta_guardar:
        img.save(ruta_guardar, format="JPEG", quality=quality)

    print(f"[ojos] Captura en {(time.time()-t0)*1000:.0f} ms, {len(b64)//1024} KB (b64).")
    return b64


def ver_pantalla(cerebro, pregunta: str, system: str = "") -> str:
    """
    Toma una captura y se la da al cerebro con visión para que responda
    tu pregunta (ej: "¿qué hay en la pantalla?").
    """
    b64 = capturar()
    return cerebro.ver(pregunta, b64, system)


def escala_monitor() -> float:
    """Factor para convertir coordenadas de la captura REDUCIDA (ancho =
    VISOR_ANCHO_MAX) a la resolución nativa del monitor. El clic por visión
    captura la pantalla reducida, pide al modelo las (x, y) en esa imagen y
    luego escala: x_real = x * factor."""
    import ctypes
    try:
        nativo = ctypes.windll.user32.GetSystemMetrics(0)
    except Exception:
        return 1.0
    return nativo / VISOR_ANCHO_MAX if nativo else 1.0


if __name__ == "__main__":
    b64 = capturar()
    print(f"Captura lista: {len(b64)//1024} KB en base64.")