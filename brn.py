# brn.py - Brain module for Jass v2.5
# Talks to an OpenAI-compatible endpoint (the LLM runs in the cloud).
# Includes vision: it can receive an image and answer questions about it.

import base64
import binascii
import re
import threading
import time

from openai import OpenAI

from config import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MODELO,
    LLM_TEMPERATURA,
    TIEMPO_MAX_LLM,
)

# ── Tunables ───────────────────────────────────────────────────
HISTORIAL_MAX_MENSAJES = 20        # hard cap on how many turns we forward
HISTORIAL_MAX_CARACTERES = 48000   # soft budget for the history (~12k tokens)
RESUMEN_MIN_OBJETIVO = 40          # never truncate below this many chars
RESUMEN_MAX_OBJETIVO = 4000        # sanity cap for resumir()
MIME_DEFAULT = "image/jpeg"
_DATA_URL = re.compile(r"^data:[^;,]+;base64,", re.IGNORECASE)


class CerebroError(RuntimeError):
    """Controlled brain failure (network, rate limit, unusable response).

    It subclasses RuntimeError so existing ``except Exception`` handlers keep
    working, and it keeps the original error text so callers can still detect
    quota/rate-limit situations (e.g. Tools/thinker.py::_es_bloqueo).
    """


if not LLM_API_KEY:
    raise CerebroError("Missing API key. Check .env (config.py).")


# ── Helpers ────────────────────────────────────────────────────

def _peso(mensaje: dict) -> int:
    """Approximate size of one message (chars; multimodal content is str()'d)."""
    contenido = mensaje.get("content")
    if isinstance(contenido, str):
        return len(contenido)
    return len(str(contenido))


def _recortar_historial(
    mensajes: list[dict] | None,
    max_mensajes: int = HISTORIAL_MAX_MENSAJES,
    max_caracteres: int = HISTORIAL_MAX_CARACTERES,
) -> list[dict]:
    """Take the newest turns that fit the budget, without breaking role pairs.

    Rules: only well-formed dicts, keep at most ``max_mensajes``, spend at most
    ``max_caracteres`` (newest messages win), and never start the slice on an
    assistant turn (the model needs the user's ask first).
    """
    if not mensajes:
        return []
    limpiados = [
        m for m in mensajes
        if isinstance(m, dict)
        and m.get("role") in ("user", "assistant", "system")
        and "content" in m
    ]
    cola = limpiados[-max_mensajes:]
    if not cola:
        return []

    total = 0
    inicio = len(cola)
    for i in range(len(cola) - 1, -1, -1):
        peso = _peso(cola[i])
        # Always keep the newest message, even if it alone blows the budget.
        if total + peso > max_caracteres and i != len(cola) - 1:
            break
        total += peso
        inicio = i
    cola = cola[inicio:]

    while cola and cola[0].get("role") != "user":
        cola.pop(0)

    if not cola:
        # The budget cut left only assistant turns: keep the latest user ask
        # (truncated if it alone exceeds the budget) instead of sending nothing.
        for m in reversed(limpiados[-max_mensajes:]):
            if m.get("role") == "user":
                contenido = m.get("content")
                if isinstance(contenido, str) and len(contenido) > max_caracteres:
                    m = {**m, "content": _recortar_texto(contenido, max_caracteres)}
                cola = [m]
                break
    return cola


def _recortar_texto(texto: str, objetivo: int) -> str:
    """Cut text to ``objetivo`` chars on a word boundary, marking the cut."""
    texto = (texto or "").strip()
    if len(texto) <= objetivo:
        return texto
    margen = max(0, objetivo - 1)          # room for the ellipsis
    corte = texto.rfind(" ", 0, margen)
    if corte < margen // 2:                # no usable boundary nearby
        corte = margen
    return texto[:corte].rstrip() + "…"


def _contenido(resp) -> str:
    """Extract the assistant text from a chat completion, or fail clearly."""
    try:
        eleccion = resp.choices[0]
    except (AttributeError, IndexError, TypeError) as e:
        raise CerebroError(f"Unexpected LLM response (no choices): {e}") from e

    contenido = getattr(getattr(eleccion, "message", None), "content", None)
    if isinstance(contenido, list):        # some providers return content parts
        contenido = "".join(
            p.get("text", "") for p in contenido if isinstance(p, dict)
        )
    texto = (contenido or "").strip()
    if not texto:
        finish = getattr(eleccion, "finish_reason", None)
        raise CerebroError(f"Empty LLM response (finish_reason={finish!r}).")
    return texto


def _limpiar_b64(imagen_b64: str) -> str:
    """Strip an accidental 'data:...;base64,' prefix and all whitespace."""
    limpio = _DATA_URL.sub("", (imagen_b64 or "").strip())
    return re.sub(r"\s+", "", limpio)


def _mime_por_magia(crudo: bytes) -> str | None:
    """Guess the image MIME type from its first bytes."""
    if crudo.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if crudo.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if crudo.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if crudo[:4] == b"RIFF" and crudo[8:12] == b"WEBP":
        return "image/webp"
    return None


# ── Brain ──────────────────────────────────────────────────────

class Cerebro:
    def __init__(self, modelo: str = None):
        self.modelo = modelo or LLM_MODELO
        self.client = OpenAI(
            api_key=LLM_API_KEY,
            base_url=LLM_BASE_URL,
            timeout=TIEMPO_MAX_LLM,
            max_retries=2,
        )
        # The thinker thread (Tools/thinker.py) and the main loop share this
        # Cerebro; RLock serializes API calls so they never overlap.
        self._lock = threading.RLock()

    # ── Internal call ──────────────────────────────────────────

    def _llamar(self, mensajes: list[dict], temperatura: float,
                timeout: float | None = None) -> str:
        """One serialized API call; network failures become CerebroError."""
        try:
            with self._lock:
                resp = self.client.chat.completions.create(
                    model=self.modelo,
                    temperature=temperatura,
                    messages=mensajes,
                    timeout=timeout or TIEMPO_MAX_LLM,
                )
        except CerebroError:
            raise
        except Exception as e:
            # Keep the original text: callers detect quota/rate limits by it.
            raise CerebroError(f"LLM call failed: {e}") from e
        return _contenido(resp)

    # ── Text (think) ───────────────────────────────────────────

    def pensar(self, system: str, mensajes_historial: list[dict] | None = None,
               *, timeout: float | None = None) -> str:
        """Send the system prompt plus recent history and return the reply.

        The history is trimmed by budget (not blindly by count) and always
        starts on a user turn. Only the last ``HISTORIAL_MAX_MENSAJES`` are
        considered, so a long conversation cannot grow the prompt forever.
        """
        mensajes: list[dict] = []
        if system:
            mensajes.append({"role": "system", "content": system})
        mensajes.extend(_recortar_historial(mensajes_historial))

        # Ensure at least one user message is present
        if not any(m.get("role") == "user" for m in mensajes):
            mensajes.append({"role": "user", "content": "..."})

        return self._llamar(mensajes, LLM_TEMPERATURA, timeout=timeout)

    # ── Vision (see) ───────────────────────────────────────────

    def ver(self, pregunta: str, imagen_b64: str, system: str = "",
            *, mime: str | None = None, timeout: float | None = None) -> str:
        """Send an image plus a question to the multimodal model.

        ``imagen_b64`` may include a ``data:...;base64,`` prefix by mistake: it
        is stripped. The MIME type is auto-detected from the image bytes unless
        ``mime`` is given, so PNG/JPEG/GIF/WebP all work.
        """
        limpio = _limpiar_b64(imagen_b64)
        if not limpio:
            raise CerebroError("Empty image: no base64 data received.")
        try:
            crudo = base64.b64decode(limpio, validate=True)
        except (binascii.Error, ValueError) as e:
            raise CerebroError(f"Invalid base64 image: {e}") from e

        tipo = (mime or _mime_por_magia(crudo) or MIME_DEFAULT).strip().lower()
        del crudo

        mensajes: list[dict] = []
        if system:
            mensajes.append({"role": "system", "content": system})
        mensajes.append({
            "role": "user",
            "content": [
                {"type": "text", "text": pregunta},
                {"type": "image_url",
                 "image_url": {"url": f"data:{tipo};base64,{limpio}"}},
            ],
        })

        return self._llamar(mensajes, 0.2, timeout=timeout)

    # ── Utility ────────────────────────────────────────────────

    def resumir(self, texto: str, objetivo: int = 400) -> str:
        """Summarize text (used to compact memory). Never raises: falls back."""
        try:
            objetivo = int(objetivo)
        except (TypeError, ValueError):
            objetivo = 400
        objetivo = max(RESUMEN_MIN_OBJETIVO, min(RESUMEN_MAX_OBJETIVO, objetivo))

        system = (
            "You are a memory compressor. "
            f"Summarize the following text in at most {objetivo} characters, "
            "keeping only important facts. Reply with only the summary."
        )
        try:
            resumen = self.pensar(
                system, [{"role": "user", "content": texto}]
            )
        except Exception:
            return _recortar_texto(texto, objetivo)
        if len(resumen) > objetivo:          # models overshoot: enforce locally
            resumen = _recortar_texto(resumen, objetivo)
        return resumen


def codificar_imagen(ruta_img: str) -> str:
    """Convert an image file to base64 (no data-url prefix)."""
    with open(ruta_img, "rb") as f:
        return base64.b64encode(f.read()).decode("ascii")


if __name__ == "__main__":
    # Self-test: fails soft (prints the error) instead of dumping a traceback.
    try:
        c = Cerebro()
        t0 = time.time()
        r = c.pensar(
            "You are a brief assistant.",
            [{"role": "user", "content": "Say only 'hello'."}],
        )
        print(f"Brain test OK ({time.time() - t0:.1f}s): {r[:60]}")
    except CerebroError as e:
        print(f"Brain test FAILED: {e}")
        raise SystemExit(1)
