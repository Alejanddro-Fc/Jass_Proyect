# ears.py - Listening module for Jass v2.5
# Records voice with sounddevice and converts to text with Google Speech Recognition.
#
# Continuous listening: waits for speech and stops after silence; returns None if not understood
# (keeps listening). Returns TECLADO sentinel if the user typed in console.

import io
import time
import wave

import numpy as np

from config import (
    IDIOMA_ESCUCHA,
    SEGUNDOS_ESCUCHA,
    SEGUNDOS_SILENCIO,
    OIDOS_UMBRAL,
    OIDOS_MARGEN,
)

RATE = 16000  # 16 kHz es suficiente para reconocimiento
BLOQUE = 1024  # ~64 ms por lectura del micro
_PREROLL = 5   # bloques previos (~0.32 s) que se guardan para no cortar tu 1ª palabra

# Marcador que devuelve escuchar() cuando el jefe teclea algo en la consola.
TECLADO = "\x00__TECLADO__\x00"


def _hay_tecla() -> bool:
    """¿Hay una tecla/Enter pendiente en la consola? (Windows).

    Sirve para no dejar el teclado muerto mientras escuchamos: si el jefe
    escribe algo, soltamos el micro y jass.py lee la línea.
    """
    try:
        import msvcrt
        return bool(msvcrt.kbhit())
    except Exception:
        return False


def escuchar(al_voz=None) -> str | None:
    """
    Escucha el micrófono de forma CONTINUA y devuelve el texto reconocido.

    - Espera a que empieces a hablar y corta tras SEGUNDOS_SILENCIO de silencio.
    - Devuelve None si no hay micrófono, si no hablaste, o si no te entendió
      (en ese caso jass.py NO responde y sigue escuchando).
    - Devuelve TECLADO si el jefe tecleó algo (jass.py lee la consola).
    - al_voz(True/False) avisa cuando empiezas/terminas de hablar.
    """
    try:
        import sounddevice as sd
    except ImportError:
        print("[oidos] Falta sounddevice (pip install sounddevice). Te paso a teclado.")
        return TECLADO

    try:
        dispositivos = sd.query_devices()
        if not dispositivos:
            print("[oidos] No hay microfono disponible. Te paso a teclado.")
            return TECLADO
    except Exception as e:
        print(f"[oidos] No pude leer los dispositivos de audio: {e}. Te paso a teclado.")
        return TECLADO

    try:
        dev = sd.query_devices(kind="input")
        nombre_dev = dev.get("name", "?") if isinstance(dev, dict) else "?"
    except Exception:
        nombre_dev = "?"
    print(f"[oidos] Escuchando... (habla cuando quieras) [mic: {nombre_dev}]")
    capturado = _grabar(al_voz=al_voz, max_seg=SEGUNDOS_ESCUCHA)
    if capturado is TECLADO:
        return TECLADO
    if capturado is None:
        return None
    return _reconocer(capturado)


def _grabar(al_voz=None, max_seg=None):
    """Graba hasta que te callas. Devuelve el audio (int16 1-D), None si no
    hubo voz, o TECLADO si el jefe tecleó algo.

    max_seg=0/None => sin límite (solo corta por silencio). Calibra el umbral
    de voz con el ruido de fondo (se adapta a tu micrófono/ambiente).
    """
    import sounddevice as sd

    def _aviso(v):
        if al_voz is not None:
            try:
                al_voz(bool(v))
            except Exception:
                pass

    piso = None              # estimación del ruido de fondo (RMS)
    umbral = float(OIDOS_UMBRAL)
    hablando = False
    t_ultima_voz = 0.0
    t_inicio = time.time()
    preroll = []
    bloques = []

    try:
        with sd.InputStream(
            samplerate=RATE, channels=1, dtype="int16", blocksize=BLOQUE
        ) as stream:
            while True:
                if _hay_tecla():
                    _aviso(False)
                    return TECLADO

                datos, _ = stream.read(BLOQUE)
                muestra = datos.flatten()
                ahora = time.time()
                rms = float(np.sqrt(np.mean(muestra.astype(np.float64) ** 2)))

                if not hablando:
                    # Aprendemos el ruido de fondo y exigimos superarlo. Sembramos
                    # el 'piso' bajo (mín con OIDOS_UMBRAL) para no perder tu
                    # primera palabra si empiezas a hablar nada más abrir el micro.
                    if piso is None:
                        piso = min(rms, float(OIDOS_UMBRAL))
                    else:
                        piso = piso * 0.9 + rms * 0.1
                    umbral = max(float(OIDOS_UMBRAL), piso * 2.0 + OIDOS_MARGEN)
                    preroll.append(muestra)
                    if len(preroll) > _PREROLL:
                        preroll.pop(0)
                    if rms > umbral:
                        hablando = True
                        t_ultima_voz = ahora
                        bloques = list(preroll)   # incluye el arranque de la frase
                        _aviso(True)
                else:
                    bloques.append(muestra)
                    if rms > umbral:
                        t_ultima_voz = ahora
                    elif (ahora - t_ultima_voz) >= SEGUNDOS_SILENCIO:
                        _aviso(False)
                        break

                limite = max_seg if max_seg else 45
                if (ahora - t_inicio) >= limite:
                    _aviso(False)
                    break
    except Exception as e:
        _aviso(False)
        print(f"[oidos] Error de grabación: {e}")
        return None

    if not hablando or not bloques:
        return None
    clip = np.concatenate(bloques)
    if clip.size == 0 or int(np.max(np.abs(clip))) < OIDOS_UMBRAL:
        return None
    return clip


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
        print("[oidos] No te entendí (sigo escuchando).")
        return None
    except sr.RequestError as e:
        print(f"[oidos] Error de conexión con Google: {e}")
        return None
    except Exception as e:
        print(f"[oidos] Error inesperado: {e}")
        return None


if __name__ == "__main__":
    print("Oído:", escuchar())
