# voz.py - La voz de Jarvis v1
# Motor por defecto: DashScope (Qwen3-TTS) con la voz "Ryan" - la misma de
# audio.wav (asistente masculino sereno, estilo JARVIS, 24 kHz).
# Fallback automático: edge-tts (Microsoft, gratis) si DashScope falla.
# Todo en la nube: tu CPU vieja no genera audio, solo lo reproduce.

import base64
import json
import wave
from pathlib import Path

import config


def _sin_sir(texto: str) -> str:
    """Ronda 19 (25/09/26): el prompt prohíbe tratarse de 'sir' (el jefe es
    'boss'), pero el modelo se lo coló en un resumen real ('Task finished,
    sir.'). Aquí se normaliza ANTES de hablar y de imprimir: 'sir' suelto
    (como palabra) pasa a 'boss'. No toca palabras que solo contengan 'sir'
    (deseo, siren, etc.) porque exige límites de palabra."""
    import re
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
    import re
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


def _reproducir_audio(ruta: Path):
    """Reproduce un wav/mp3 con pygame (ya instalado en tu env)."""
    import pygame
    pygame.mixer.init()
    # Detener música previa para no solaparse
    pygame.mixer.music.stop()
    pygame.mixer.music.load(str(ruta))
    pygame.mixer.music.set_volume(config.VOZ_VOLUMEN)   # Ronda 12: -30%
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        import time
        time.sleep(0.05)
    pygame.mixer.quit()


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
                if len(resp.content) < 44:   # menos que la cabecera WAV
                    return "DashScope audio vacío"
                ruta.write_bytes(resp.content)
                return ""
    except Exception as e:
        return f"DashScope conexión: {e}"

    return "DashScope respondió sin audio"


def _sintetizar_dashscope(texto: str, ruta: Path) -> str:
    import asyncio
    return asyncio.run(_sintetizar_dashscope_async(texto, ruta))


# ── Motor 2: edge-tts (fallback gratis) ───────────────────────────────────
def _sintetizar_edge(texto: str, ruta: Path) -> str:
    """Guarda un mp3 con edge-tts. Devuelve "" si funciona, o un error."""
    try:
        import edge_tts
    except ImportError:
        return "edge-tts no está instalado (pip install edge-tts)."

    try:
        import asyncio
        comunicar = edge_tts.Communicate(texto, config.VOZ_NOMBRE, rate=config.VOZ_VELOCIDAD)
        asyncio.run(comunicar.save(str(ruta)))
    except Exception as e:
        return f"edge-tts: {e}"
    return ""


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

    error = ""
    ruta = None
    if config.VOZ_MOTOR == "dashscope" and config.DASHSCOPE_API_KEY:
        ruta = config.AUDIO_TMP / "ultima_voz.wav"
        error = _sintetizar_dashscope(texto, ruta)
        if error:
            print(f"[voz] DashScope no disponible ({error}) → edge-tts")
            ruta = config.AUDIO_TMP / "ultima_voz.mp3"
            error = _sintetizar_edge(texto, ruta)
    else:
        ruta = config.AUDIO_TMP / "ultima_voz.mp3"
        error = _sintetizar_edge(texto, ruta)

    if error:
        return f"No pude generar la voz: {error}"

    if not ruta.exists() or ruta.stat().st_size == 0:
        return "El TTS generó un archivo vacío."

    print(f"[voz] {texto[:80]}")

    if sincrono:
        _reproducir_audio(ruta)
    else:
        import threading
        threading.Thread(target=_reproducir_audio, args=(ruta,), daemon=True).start()
    return "Ok."


def hablar_en_hilo(texto: str):
    """Habla en un hilo aparte: el agente no se congela mientras suena la voz."""
    import threading
    threading.Thread(target=hablar, args=(texto, True), daemon=True).start()


if __name__ == "__main__":
    # Prueba rápida
    hablar("Hola jefe, sistema Jarvis en línea.")