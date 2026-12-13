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
    SEGUNDOS_MAX_GRABACION,
    OIDOS_UMBRAL,
    OIDOS_MARGEN,
    OIDOS_HISTERESIS,
    OIDOS_TIMEOUT_RED,
    OIDOS_MAX_FALLOS,
    OIDOS_ESPERA_FALLO,
)

RATE = 16000  # 16 kHz es suficiente para reconocimiento
BLOQUE = 1024  # ~64 ms por lectura del micro
_PREROLL = 5   # bloques previos (~0.32 s) que se guardan para no cortar tu 1ª palabra

# Marcador que devuelve escuchar() cuando el jefe teclea algo en la consola.
TECLADO = "\x00__TECLADO__\x00"


class OidosError(RuntimeError):
    """Fallo REAL del micrófono (dispositivo, driver, búfer).

    Se distingue de 'no hablaste' (None) y de 'no te entendí' (None) para que
    un micro desconectado no se confunda con una frase vacía ni reintente en
    bucle sin pausa.
    """


_fallos_seguidos = 0   # fallos de micrófono consecutivos (para el backoff)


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
    - Devuelve None si no hablaste o si no te entendió (jass.py NO responde y
      sigue escuchando), y también tras un fallo de micrófono puntual.
    - Devuelve TECLADO si el jefe tecleó algo (jass.py lee la consola) o si el
      micrófono falla OIDOS_MAX_FALLOS veces seguidas: sin eso, un micro
      desconectado reintentaba para siempre y llenaba la consola de errores.
    - al_voz(True/False) avisa cuando empiezas/terminas de hablar.
    """
    global _fallos_seguidos

    try:
        import sounddevice as sd
    except ImportError:
        print("[oidos] Falta sounddevice (pip install sounddevice). Te paso a teclado.")
        return TECLADO

    # Una sola consulta: si no hay dispositivo de ENTRADA por defecto, esto
    # lanza y no tiene sentido abrir un stream (antes se listaban todos).
    try:
        dev = sd.query_devices(kind="input")
    except Exception as e:
        print(f"[oidos] No hay micrófono disponible ({e}). Te paso a teclado.")
        return TECLADO
    nombre_dev = dev.get("name", "?") if isinstance(dev, dict) else str(dev)

    print(f"[oidos] Escuchando... (habla cuando quieras) [mic: {nombre_dev}]")
    try:
        capturado = _grabar(al_voz=al_voz, max_seg=SEGUNDOS_ESCUCHA)
    except OidosError as e:
        _fallos_seguidos += 1
        if _fallos_seguidos >= OIDOS_MAX_FALLOS:
            print(f"[oidos] El micrófono no responde tras {_fallos_seguidos} "
                  f"intentos ({e}). Te paso a teclado: revisa el dispositivo "
                  f"y reinicia Jass.")
            _fallos_seguidos = 0
            return TECLADO
        espera = min(5.0, OIDOS_ESPERA_FALLO * (2 ** (_fallos_seguidos - 1)))
        print(f"[oidos] Fallo del micrófono ({_fallos_seguidos}/{OIDOS_MAX_FALLOS}): "
              f"{e}. Reintento en {espera:.1f} s.")
        time.sleep(espera)
        return None

    _fallos_seguidos = 0
    if capturado is TECLADO:
        return TECLADO
    if capturado is None:
        return None
    return _reconocer(capturado)


def _grabar(al_voz=None, max_seg=None):
    """Graba hasta que te callas. Devuelve el audio (int16 1-D), None si no
    hubo voz, o TECLADO si el jefe tecleó algo.

    max_seg=0/None => se usa SEGUNDOS_MAX_GRABACION (0 = sin tope). El tope se
    cuenta desde que EMPIEZAS a hablar, no desde que se abre el micro, así que
    esperar en silencio nunca recorta la frase. Calibra el umbral de voz con el
    ruido de fondo (piso adaptativo) y usa histéresis para cortar.

    Lanza OidosError si el dispositivo/búfer falla: escuchar() decide ahí si
    reintenta con espera o pasa a teclado.
    """
    import sounddevice as sd

    estado_aviso = {"v": None}

    def _aviso(v):
        """al_voz() protegido y sin repetir el mismo estado."""
        v = bool(v)
        if estado_aviso["v"] == v:
            return
        estado_aviso["v"] = v
        if al_voz is not None:
            try:
                al_voz(v)
            except Exception:
                pass

    piso = None              # estimación del ruido de fondo (RMS)
    umbral = float(OIDOS_UMBRAL)
    umbral_corte = umbral    # más bajo: solo se usa mientras hablas (histéresis)
    hablando = False
    t_ultima_voz = 0.0
    t_inicio_voz = 0.0
    preroll = []
    bloques = []
    desbordes = 0
    limite = max_seg if max_seg else SEGUNDOS_MAX_GRABACION

    try:
        with sd.InputStream(
            samplerate=RATE, channels=1, dtype="int16", blocksize=BLOQUE
        ) as stream:
            while True:
                if _hay_tecla():
                    _aviso(False)
                    return TECLADO

                datos, desbordo = stream.read(BLOQUE)
                if desbordo:
                    desbordes += 1
                muestra = datos.flatten()
                ahora = time.time()
                rms = float(np.sqrt(np.mean(muestra.astype(np.float64) ** 2)))

                if not hablando:
                    # Aprendemos el ruido de fondo y exigimos superarlo. El piso
                    # se ACOTA a OIDOS_UMBRAL: si el micro abre justo cuando ya
                    # estás hablando (o hay un golpe), un EMA sin tope sube el
                    # umbral por encima de tu propia voz y no dispara nunca
                    # (visto en pruebas: RMS 400 -> umbral 500). El margen es
                    # aditivo, no duplicado, por el mismo motivo.
                    if piso is None:
                        piso = min(rms, float(OIDOS_UMBRAL))
                    else:
                        piso = min(piso * 0.9 + rms * 0.1, float(OIDOS_UMBRAL))
                    umbral = max(float(OIDOS_UMBRAL), piso + OIDOS_MARGEN)
                    preroll.append(muestra)
                    if len(preroll) > _PREROLL:
                        preroll.pop(0)
                    if rms > umbral:
                        hablando = True
                        t_ultima_voz = ahora
                        t_inicio_voz = ahora
                        # Mientras hablas exigimos menos (umbral * histéresis)
                        # para no cortar en una pausa breve al pensar la frase.
                        umbral_corte = umbral * OIDOS_HISTERESIS
                        bloques = list(preroll)   # incluye el arranque de la frase
                        _aviso(True)
                else:
                    bloques.append(muestra)
                    if rms > umbral_corte:
                        t_ultima_voz = ahora
                    elif (ahora - t_ultima_voz) >= SEGUNDOS_SILENCIO:
                        _aviso(False)
                        break
                    if limite and (ahora - t_inicio_voz) >= limite:
                        print(f"[oidos] Corte por tope de {limite:.0f} s "
                              f"(SEGUNDOS_MAX_GRABACION; 0 = sin tope).")
                        _aviso(False)
                        break
    except KeyboardInterrupt:
        _aviso(False)
        raise
    except Exception as e:
        _aviso(False)
        raise OidosError(f"{type(e).__name__}: {e}") from e

    if desbordes:
        # xruns: el sistema no nos dio muestras a tiempo. No rompen el flujo,
        # pero conviene verlo si el reconocimiento empieza a fallar.
        print(f"[oidos] Aviso: {desbordes} bloque(s) perdidos por "
              f"desbordamiento del búfer de audio.")

    if not hablando or not bloques:
        return None
    clip = np.concatenate(bloques)
    if clip.size == 0 or int(np.abs(clip.astype(np.int32)).max()) < OIDOS_UMBRAL:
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
        try:
            # Desde SpeechRecognition 3.x: operation_timeout es el tope de red.
            texto = r.recognize_google(audio, language=IDIOMA_ESCUCHA,
                                       operation_timeout=OIDOS_TIMEOUT_RED)
        except TypeError:
            # Versión vieja sin el parámetro: se llama igual (riesgo aceptado).
            texto = r.recognize_google(audio, language=IDIOMA_ESCUCHA)
        print(f"[oidos] Dijiste: {texto}")
        return texto.strip() or None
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
