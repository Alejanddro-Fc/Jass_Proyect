# brn.py - Brain module for Jass v2.5
# Uses OpenRouter API key to call the LLM in the cloud.
# Includes vision: can receive an image and analyze it.

import base64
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

# Friendly error if key is missing
if not LLM_API_KEY:
    raise RuntimeError("Falta la API key. Revisa .env (config.py).")


class Cerebro:
    def __init__(self, modelo: str = None):
        self.modelo = modelo or LLM_MODELO
        self.client = OpenAI(
            api_key=LLM_API_KEY,
            base_url=LLM_BASE_URL,
            timeout=TIEMPO_MAX_LLM,
            max_retries=2,
        )
        # Sentinel (background thread) and main loop share this Cerebro; RLock serializes API calls.
        self._lock = threading.RLock()

    # ── Text (think) ─────────────────────────────────────────

    def pensar(self, system: str, mensajes_historial: list[dict] | None = None) -> str:
        """
        Send the system prompt plus conversation history and return the model response.
        mensajes_historial is a list of dicts with 'role' and 'content'.
        """
        mensajes = []
        if system:
            mensajes.append({"role": "system", "content": system})
        if mensajes_historial:
            # Corta para no pasarse del contexto (200k es generoso, pero se prudente)
            mensajes.extend(mensajes_historial[-20:])

        # Ensure at least one user message is present
        if not any(m.get("role") == "user" for m in mensajes):
            mensajes.append({"role": "user", "content": "..."})

        with self._lock:
            resp = self.client.chat.completions.create(
                model=self.modelo,
                temperature=LLM_TEMPERATURA,
                messages=mensajes,
            )
        return (resp.choices[0].message.content or "").strip()

    # ── Vision (ver) ───────────────────────────────────────────

    def ver(self, pregunta: str, imagen_b64: str, system: str = "") -> str:
        """
        Send an image (base64, no "data:..." prefix) with a question to the multimodal model.
        """
        URL_IMG = f"data:image/jpeg;base64,{imagen_b64}"

        mensajes = []
        if system:
            mensajes.append({"role": "system", "content": system})
        mensajes.append({
            "role": "user",
            "content": [
                {"type": "text", "text": pregunta},
                {"type": "image_url", "image_url": {"url": URL_IMG}},
            ],
        })

        with self._lock:
            resp = self.client.chat.completions.create(
                model=self.modelo,
                temperature=0.2,
                messages=mensajes,
            )
        return (resp.choices[0].message.content or "").strip()

    # ── Utility ───────────────────────────────────────────────

    def resumir(self, texto: str, objetivo: int = 400) -> str:
        """Summarize text (useful for compacting memory)."""
        system = (
            "You are a memory compressor. "
            f"Summarize the following text in at most {objetivo} characters, "
            "keeping only important facts. Reply with only the summary."
        )
        try:
            return self.pensar(system, [{"role": "user", "content": texto}])
        except Exception:
            return texto[:objetivo]  # offline fallback


def codificar_imagen(ruta_img: str) -> str:
    """Convert an image file to base64."""
    with open(ruta_img, "rb") as f:
        return base64.b64encode(f.read()).decode("ascii")


if __name__ == "__main__":
    # Self-test
    import config
    c = Cerebro()
    t0 = time.time()
    r = c.pensar("You are a brief assistant.", [{"role": "user", "content": "Say only 'hello'."}])
    print(f"Brain test OK ({time.time()-t0:.1f}s): {r[:60]}")