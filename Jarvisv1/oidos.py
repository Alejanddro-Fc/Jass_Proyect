# oidos.py - Los oídos de Jarvis v1
# Graba tu voz con sounddevice (ya instalado, sin pyaudio) y la convierte
# a texto con Google Speech Recognition (gratis, sin key).
# Si no hay micrófono o falla, devuelve None y jarvis.py usa el teclado.

import io
import wave
import numpy as np
from config import IDIOMA_ESCUCHA, SEGUNDOS_ESCUCHA, SEGUNDOS_SILENCIO

RATE = 16000  # 16 kHz es suficiente para reconocimiento


def escuchar() -> str | None:
    """
    Graba desde el micrófono y devuelve el texto reconocido.
    Devuelve None si no hay micrófono, se cancela o falla el reconocimiento.
    """
    try:
        import sounddevice as sd
    except ImportError:
        return None

    print(f"[oidos] Escuchando ({SEGUNDOS_ESCUCHA}s máx)...")

    try:
        # Verificar que hay micrófono
        if not sd.default.device or len(sd.query_devices()) == 0:
            return None

        clip = sd.rec(
            int(SEGUNDOS_ESCUCHA * RATE),
            samplerate=RATE,
            channels=1,
            dtype="int16",
        )
        sd.wait()
    except Exception as e:
        print(f"[oidos] Error de grabación: {e}")
        return None

    # Normalizar volumen (quita silencio al inicio/fin)
    data = clip.flatten()
    if len(data) == 0 or np.max(np.abs(data)) < 50:  # demasiado silencio
        return None

    return _reconocer(data)


def _reconocer(clip: np.ndarray) -> str | None:
    """Convierte el audio a texto usando SpeechRecognition + Google."""
    try:
        import speech_recognition as sr
    except ImportError:
        print("[oidos] Falta SpeechRecognition (pip install SpeechRecognition).")
        return None

    # Escribir wav en memoria
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)  # int16
        w.setframerate(RATE)
        w.writeframes(clip.tobytes())
    buf.seek(0)

    r = sr.Recognizer()
    try:
        with sr.AudioFile(buf) as fuente:
            audio = r.record(fuente)
        texto = r.recognize_google(audio, language=IDIOMA_ESCUCHA)
        print(f"[oidos] Dijiste: {texto}")
        return texto.strip()
    except sr.UnknownValueError:
        print("[oidos] No te entendí.")
        return None
    except sr.RequestError as e:
        print(f"[oidos] Error de conexión con Google: {e}")
        return None
    except Exception as e:
        print(f"[oidos] Error inesperado: {e}")
        return None


if __name__ == "__main__":
    t = escuchar()
    print("Oído:", t)