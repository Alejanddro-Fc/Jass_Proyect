# cerebro.py - El cerebro de Jarvis v1
# Usa tu key de OpenRouter (misma de main.py) - llama al LLM en la nube,
# por lo que tu vieja CPU NO paga el costo de pensar.
# Incluye visión: puede recibir una imagen y describirla/analizarla.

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

# Error amigable si falta la key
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
        # R23.1: el centinela (hilo aparte) y el bucle principal comparten
        # este Cerebro. RLock serializa las llamadas a la API: si el jefe le
        # está escribiendo, el centinela espera (y viceversa). El chat SIEMPRE
        # tiene prioridad porque el centinela tiene su propio throttle.
        self._lock = threading.RLock()

    # ── Texto (pensar) ─────────────────────────────────────────

    def pensar(self, system: str, mensajes_historial: list[dict] | None = None) -> str:
        """
        Envía el mensaje del usuario con el system prompt y devuelve
        la respuesta del modelo. El historial se pasa como lista de
        mensajes previos (dict con 'role' y 'content').
        """
        mensajes = []
        if system:
            mensajes.append({"role": "system", "content": system})
        if mensajes_historial:
            # Corta para no pasarse del contexto (200k es generoso, pero se prudente)
            mensajes.extend(mensajes_historial[-20:])

        # Gemini exige al menos un mensaje con rol "user" (contents no vacío)
        if not any(m.get("role") == "user" for m in mensajes):
            mensajes.append({"role": "user", "content": "..."})

        with self._lock:
            resp = self.client.chat.completions.create(
                model=self.modelo,
                temperature=LLM_TEMPERATURA,
                messages=mensajes,
            )
        return (resp.choices[0].message.content or "").strip()

    # ── Visión (ver) ───────────────────────────────────────────

    def ver(self, pregunta: str, imagen_b64: str, system: str = "") -> str:
        """
        Envía una imagen (en base64) junto a la pregunta al modelo multimodal.
        imagen_b64: cadena base64 SIN el prefijo "data:...".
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

    # ── Utilidad ───────────────────────────────────────────────

    def resumir(self, texto: str, objetivo: int = 400) -> str:
        """Resume cualquier texto (útil para compactar memoria)."""
        system = (
            "Eres un compresor de memoria. "
            f"Resume el siguiente texto en máximo {objetivo} caracteres, "
            "conservando solo hechos importantes. Responde SOLO el resumen."
        )
        try:
            return self.pensar(system, [{"role": "user", "content": texto}])
        except Exception:
            return texto[:objetivo]  # fallback sin red


def codificar_imagen(ruta_img: str) -> str:
    """Convierte un archivo de imagen a base64 (para el cerebro)."""
    with open(ruta_img, "rb") as f:
        return base64.b64encode(f.read()).decode("ascii")


if __name__ == "__main__":
    # Auto-prueba
    import config
    c = Cerebro()
    t0 = time.time()
    r = c.pensar("Eres un asistente breve.", [{"role": "user", "content": "Di solo 'hola'."}])
    print(f"Prueba cerebro OK ({time.time()-t0:.1f}s): {r[:60]}")