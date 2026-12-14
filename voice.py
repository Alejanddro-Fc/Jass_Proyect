# voice.py - Voice module for Jass v2.5
# Default engine: DashScope (Qwen3-TTS, voice "Ryan"); automatic fallback to edge-tts if unavailable.
# Audio is synthesized in the cloud; local machine only plays it.

import asyncio
import base64
import json
import re
import threading
import time
import wave
from pathlib import Path
import config
import pygame
import pygame.mixer   # Ronda 34: import en el hilo principal. Importarlo desde
                      # varios hilos a la vez provoca _DeadlockError de importlib.


def _sin_sir(texto: str) -> str:
    """Ronda 19 (25/09/26): el prompt prohíbe tratarse de 'sir' (el jefe es
    'boss'), pero el modelo se lo coló en un resumen real ('Task finished,
    sir.'). Aquí se normaliza ANTES de hablar y de imprimir: 'sir' suelto
    (como palabra) pasa a 'boss'. No toca palabras que solo contengan 'sir'
    (deseo, siren, etc.) porque exige límites de palabra."""
    return re.sub(r"\bsir\b", "boss", texto or "", flags=re.IGNORECASE)


def _limpiar_texto_hablado(texto: str) -> str:
    """Ronda 13 (23/09/26): deja el texto listo para el TTS.
    - Quita markdown que el cerebro a veces mete ('*Titulo*' se leía como
      'star Titulo star', '**negrita**', `codigo`, # encabezado, > cita)
    - Colapsa '...'/'…' y espacios/saltos de línea (edge-tts hace pausas
      largas ahí) — eso es lo que más ralentiza la voz.
    Ronda 19: normaliza 'sir' → 'boss' (el jefe no es 'sir').
    Devuelve una sola línea limpia (los guiones bajos se respetan: son parte
    de nombres reales de archivos)."""
    t = texto
    t = re.sub(r"```.*?```", " ", t, flags=re.DOTALL)   # bloques de código
    t = re.sub(r"`+", "", t)                              # backticks sueltos
    t = re.sub(r"\*+", "", t)                             # asteriscos (cursiva/negrita)
    t = re.sub(r"(?m)^\s*#{1,6}\s*", "", t)               # encabezados markdown
    t = re.sub(r"(?m)^\s*>\s*", "", t)                    # citas
    t = re.sub(r"[…]{2,}", ".", t)                        # elipsis unicode
    t = re.sub(r"\.{2,}", ".", t)                         # puntos repetidos
    t = re.sub(r"\s+", " ", t)                            # espacios, tabulaciones y nuevas líneas
    return _sin_sir(t).strip()


_repro_lock = threading.Lock()
_mixer_iniciado = False


def _run_async(coro_factory):
    """Ejecuta una corrutina de forma segura incluso si ya hay un event loop en el hilo."""
    try:
        return asyncio.run(coro_factory())
    except RuntimeError as e:
        if "running event loop" in str(e).lower():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                return ex.submit(lambda: asyncio.run(coro_factory())).result()
        raise

def _reproducir_audio(ruta: Path):
    """Reproduce un wav/mp3 con pygame (ya instalado en tu env).
    Ronda 34 (18/10/26): arreglado el 'Audio device hasn't been opened'.
    Solución: lock serializa reproducciones; mixer inicializado una vez y no se cierra (quit)
    para evitar access violation en Windows entre hilos."""
    global _mixer_iniciado
    with _repro_lock:
        if not _mixer_iniciado or not pygame.mixer.get_init():
            pygame.mixer.init()
            _mixer_iniciado = True
        pygame.mixer.music.stop()
        pygame.mixer.music.load(str(ruta))
        pygame.mixer.music.set_volume(config.VOZ_VOLUMEN)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            time.sleep(0.05)
        pygame.mixer.music.stop()
        try:
            pygame.mixer.music.unload()
        except Exception:
            pass


# ── Motor 1: DashScope / Qwen3-TTS (voz "Ryan", la del audio.wav) ─────────
async def _sintetizar_dashscope_async(texto: str, ruta: Path) -> str:
    """Llama a Qwen3-TTS en streaming (SSE) y guarda el WAV 24 kHz mono.
    La API devuelve un enlace directo al .wav (o audio base64 por chunks).
    Devuelve "" si funciona, o un mensaje de error."""
    import httpx

    headers = {
        "Authorization": f"Bearer {config.DASHSCOPE_API_KEY}",
        "Content-Type": "application/json",
        "X-DashScope-SSSE": "enable",   # streaming SSE: audio por chunks
    }
    payload = {
        "model": config.DASHSCOPE_MODELO,
        "input": {
            "text": texto,
            "voice": config.DASHSCOPE_VOZ,
            "language_type": "Auto",
        },
        "parameters": {
            "sample_rate": config.DASHSCOPE_SAMPLE_RATE,
        },
        "stream": True,
    }

    chunks_pcm = []
    audio_url = None
    try:
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as http_client:
            async with http_client.stream(
                "POST", config.DASHSCOPE_URL, json=payload, headers=headers
            ) as response:
                if response.status_code != 200:
                    cuerpo = (await response.aread()).decode("utf-8", errors="ignore")
                    return f"DashScope error {response.status_code}: {cuerpo[:200]}"

                async for linea in response.aiter_lines():
                    # Según la llamada, el SSE llega como JSON plano o con prefijo "data:"
                    if linea.startswith("data:"):
                        dato = linea[5:].strip()
                    else:
                        dato = linea.strip()
                    if not dato:
                        continue
                    try:
                        evento = json.loads(dato)
                    except json.JSONDecodeError:
                        continue
                    out = evento.get("output", {})
                    audio_b64 = out.get("audio", {}).get("data")
                    if audio_b64:
                        chunks_pcm.append(base64.b64decode(audio_b64))
                    if not audio_url and out.get("audio", {}).get("url"):
                        audio_url = out["audio"]["url"]
                    if out.get("finish_reason") == "stop":
                        break

            # Caso A: audio viene en base64 por chunks → armar el WAV
            if chunks_pcm:
                with wave.open(str(ruta), "wb") as w:
                    w.setnchannels(1)                       # mono
                    w.setsampwidth(2)                       # int16
                    w.setframerate(config.DASHSCOPE_SAMPLE_RATE)
                    w.writeframes(b"".join(chunks_pcm))
                return ""

            # Caso B: la API devuelve URL directa al .wav → descargarlo
            if audio_url:
                resp = await http_client.get(audio_url)
                if resp.status_code != 200:
                    return f"DashScope descarga {resp.status_code}"
                if len(resp.content) < 44:
                    return "DashScope audio vacío"
                if len(resp.content) > 20 * 1024 * 1024:
                    return "DashScope audio demasiado grande"
                if resp.content[:4] != b"RIFF":
                    return "DashScope no devolvió un WAV válido"
                ruta.write_bytes(resp.content)
                return ""
    except Exception as e:
        return f"DashScope conexión: {e}"

    return "DashScope respondió sin audio"


def _sintetizar_dashscope(texto: str, ruta: Path) -> str:
    return _run_async(lambda: _sintetizar_dashscope_async(texto, ruta))


# ── Motor 2: edge-tts (fallback gratis) ───────────────────────────────────
def _sintetizar_edge(texto: str, ruta: Path) -> str:
    """Guarda un mp3 con edge-tts. Devuelve "" si funciona, o un error."""
    try:
        import edge_tts
    except ImportError:
        return "edge-tts no está instalado (pip install edge-tts)."

    try:
        comunicar = edge_tts.Communicate(texto, config.VOZ_NOMBRE, rate=config.VOZ_VELOCIDAD)
        _run_async(lambda: comunicar.save(str(ruta)))
    except Exception as e:
        return f"edge-tts: {e}"
    return ""


def _ruta_unica(extension: str) -> Path:
    """Nombre de archivo ÚNICO por frase para evitar PermissionError en Windows."""
    return config.AUDIO_TMP / f"voz_{time.time_ns()}.{extension}"


def _limpiar_audios_antiguos(umbral_seg: float = 10.0):
    """Borra audios antiguos (mejor esfuerzo). Umbral alto para no tocar archivos en uso."""
    ahora = time.time()
    for pat in ("voz_*.mp3", "voz_*.wav", "ultima_voz.mp3", "ultima_voz.wav"):
        for f in config.AUDIO_TMP.glob(pat):
            try:
                if ahora - f.stat().st_mtime < umbral_seg:
                    continue
                f.unlink()
            except OSError:
                pass


def hablar(texto: str, sincrono: bool = True) -> str:
    """
    Convierte texto a audio y lo reproduce.
    - Usa DashScope (voz "Ryan") si hay key; si falla, edge-tts.
    - sincrono=True: espera a que termine el audio (normal)
    - sincrono=False: devuelve ya (para no bloquear el loop si quieres fluidez)
    Devuelve mensaje de estado.
    """
    if not config.HABLAR:
        return "[voz desactivada en config]"
    if not texto or not texto.strip():
        return ""

    texto = _limpiar_texto_hablado(texto)   # Ronda 13: fuera markdown y pausas
    if not texto:
        return ""

    config.AUDIO_TMP.mkdir(parents=True, exist_ok=True)
    # En modo async no limpiamos para no borrar archivos que puedan estar sonando en otro hilo
    if sincrono:
        _limpiar_audios_antiguos(umbral_seg=10.0)

    # Cadena de motores: intenta el configurado primero, luego el otro
    motor_cfg = (getattr(config, "VOZ_MOTOR", "dashscope") or "dashscope").lower().strip()
    if motor_cfg not in ("dashscope", "edge"):
        motor_cfg = "dashscope"
    motores = [motor_cfg]
    motores.append("edge" if motor_cfg == "dashscope" else "dashscope")

    error = ""
    ruta = None
    for motor in motores:
        if motor == "dashscope":
            if not config.DASHSCOPE_API_KEY:
                error = "sin DASHSCOPE_API_KEY en .env"
                continue
            ruta = _ruta_unica("wav")       # Ronda 31: nombre único por frase
            error = _sintetizar_dashscope(texto, ruta)
        else:  # edge-tts
            ruta = _ruta_unica("mp3")       # Ronda 31: nombre único por frase
            error = _sintetizar_edge(texto, ruta)

        # Éxito = sin error Y con archivo real (edge-tts a veces deja 0 bytes)
        if not error and ruta.exists() and ruta.stat().st_size > 0:
            break
        if not error:
            error = "el TTS generó un archivo vacío"
        print(f"[voz] {motor} sin audio ({error}) -> siguiente motor")
        ruta = None

    if ruta is None:
        return f"No pude generar la voz: {error}"

    print(f"[voz] {texto[:80]}")

    if sincrono:
        _reproducir_audio(ruta)
    else:
        import threading
        threading.Thread(target=_reproducir_audio, args=(ruta,), daemon=True).start()
    return "Ok."


def hablar_en_hilo(texto: str):
    """Habla en un hilo aparte: el agente no se congela mientras suena la voz."""
    threading.Thread(target=hablar, args=(texto, True), daemon=True).start()


if __name__ == "__main__":
    # Prueba rápida
    hablar("Hola jefe, sistema Jass en línea.")