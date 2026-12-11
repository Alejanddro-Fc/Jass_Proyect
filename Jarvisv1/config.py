# config.py - Configuración central de Jarvis v1
# Todo lo que se puede ajustar sin tocar el código vive aquí.
# Las API keys se leen desde .env (nunca van en el código).

from pathlib import Path

# --- Rutas ---
BASE_DIR = Path(__file__).resolve().parent          # Carpeta Jarvisv1
PROYECTOS_DIR = BASE_DIR.parent                     # Carpeta Proyectos.py
MEMORIA_FILE = BASE_DIR / "memoria.json"            # Memoria persistente
AUDIO_TMP = BASE_DIR / "tmp_audio"                  # Audios temporales de voz


# --- Cargar .env (parser mínimo, sin dependencias) ---
def _cargar_env(ruta: Path) -> dict:
    """Lee un archivo .env simple (clave=valor, # comentarios, sin export)."""
    env = {}
    if not ruta.exists():
        return env
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, _, valor = linea.partition("=")
        env[clave.strip()] = valor.strip().strip('"').strip("'")
    return env


_env = _cargar_env(BASE_DIR / ".env")

# --- Cerebro (LLM) ---
# Gemini por el endpoint OpenAI-compatible (misma key que usa tu visión,
# verificada funcionando). Si algún día renuevas OpenRouter, cambia aquí.
GEMINI_API_KEY = _env.get("GEMINI_API_KEY", "")
OPENROUTER_API_KEY = _env.get("OPENROUTER_API_KEY", "")
DASHSCOPE_API_KEY = _env.get("DASHSCOPE_API_KEY", "")   # voz Qwen3-TTS (voz "Ryan")
LLM_API_KEY = GEMINI_API_KEY or OPENROUTER_API_KEY   # la que esté disponible
LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
LLM_MODELO = "gemini-3.1-flash-lite"    # Modelo: cerebro + visión (rápido y gratis)
LLM_TEMPERATURA = 0.3               # Baja = respuestas más predecibles
TIEMPO_MAX_LLM = 60                 # Segundos de espera por llamada

# --- Memoria ---
MEMORIA_MAX_ENTRADAS = 60           # Techo duro: no crece sin límite
MEMORIA_CONTEXTO = 8                # Últimas N entradas que ve el cerebro
MEMORIA_MIN_PARA_RESUMIR = 30       # Desde cuántas entradas se sugiere resumir

# --- Voz (salida) ---
# Motor "edge" = edge-tts de Microsoft. Motor "dashscope" = Qwen3-TTS.
# La voz elegida (verificada por Aaron, 18/09/26): en-GB-RyanNeural,
# británica masculina pulida estilo JARVIS (la mejor de las probadas).
VOZ_MOTOR = "edge"

# edge-tts: voz principal
VOZ_NOMBRE = "en-GB-RyanNeural"      # británica moderna, estilo JARVIS
VOZ_VELOCIDAD = "+0%"               # igual que la muestra que aprobó Aaron
HABLAR = True                       # False = solo texto en consola

# DashScope (Qwen3-TTS) - alternativa si algún día quieres volver
DASHSCOPE_URL = "https://dashscope-intl.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
DASHSCOPE_MODELO = "qwen3-tts-flash"
DASHSCOPE_VOZ = "Ryan"              # la del audio.wav original (24 kHz)
DASHSCOPE_SAMPLE_RATE = 24000

# --- Oídos (entrada) ---
IDIOMA_ESCUCHA = "es-MX"            # Idioma que entiende tu micrófono (latino)
SEGUNDOS_ESCUCHA = 6                # Máx. segundos por orden hablada
SEGUNDOS_SILENCIO = 2               # Corta la orden tras N segundos de silencio

# --- Ojos (visión) ---
VISOR_ANCHO_MAX = 800              # Se reduce la captura a este ancho antes de enviarla
VISOR_QUALITY = 50                 # Calidad JPEG (menor = más rápido)

# --- Autoverificación visual (ronda 8, 19/09/26) ---
# Tras CADA acción de una secuencia, Jarvis captura la pantalla y pregunta al
# cerebro si el efecto esperado se ve. Si responde PROBLEM, detiene la secuencia
# y avisa al usuario (en vez de seguir a ciegas como antes).
VERIFICAR_VISUAL = True            # False = volver al comportamiento viejo
VERIFICAR_VISUAL_ESPERA = 0.9      # Segundos que espera a que la UI se estabilice
# En aperturas, si la PRIMERA foto da PROBLEM, espera esto y toma una SEGUNDA:
# solo corta la secuencia si AMBAS confirman el fallo (Spotify tarda en pintar).
VERIFICAR_VISUAL_REINTENTO = 4.0
# Acciones en las que NO vale la pena verificar (no cambian la pantalla):
# esperar (tiempo muerto), herramientas de red/archivos (su efecto no es
# visual; verificar ahí solo ralentiza y da falsos PROBLEM).
VERIFICAR_VISUAL_OMITIR = {
    "esperar", "comando_powershell", "guardar_archivo",
    "buscar_web", "leer_url", "youtube_transcript", "leer_x", "leer_pdf",
    "investigar", "cageero_live", "ver_pantalla",
}

# --- Reintentos automáticos (ronda 10, 20/09/26) ---
# Cuando algo INTERFIERE con una acción (la verificación visual da PROBLEM o
# la herramienta devuelve un error), Jarvis la vuelve a intentar solo, hasta
# REINTENTOS_MAX intentos por acción, en vez de cortar a la primera. El
# resumen final hablado dice cuántos intentos necesitó (y si al final falló,
# lo reporta con honestidad).
REINTENTOS_MAX = 3              # máx. intentos por acción (1 = nunca reintentar)
REINTENTOS_ESPERA = 2.5         # pausa entre reintentos (segundos)

# --- Resumen por voz de investigaciones (ronda 10, 20/09/26) ---
# Herramientas de INFORMACIÓN: cuando se usan, el resumen final hablado es un
# RESUMEN de lo encontrado (no solo "task finished, sir"). El cerebro
# condensa los resultados crudos en 2-3 frases que Jarvis dice en voz alta.
HERRAMIENTAS_INFO = {
    "buscar_web", "leer_url", "youtube_transcript", "leer_x", "leer_pdf",
    "investigar", "cageero_live", "ver_pantalla",
}

# --- Apps conocidas para abrir/cerrar (manos.py) ---
# nombre_clave: (comando_apertura, proceso_exe)
APPS = {
    "spotify":   ("start spotify",                  "spotify.exe"),
    "brave":     ("start brave",                    "brave.exe"),
    "chrome":    ("start chrome",                   "chrome.exe"),
    "prism":     ("start prismlauncher",            "prismlauncher.exe"),
    "archivos":  ("start explorer",                 "explorer.exe"),
    "discord":   ("start discord",                  "Discord.exe"),
    "roblox":    ("start roblox",                   "RobloxPlayerBeta.exe"),
    "stardew":   (r"start shell:AppsFolder\StardewValley_m5yw3agwkjkhx!StardewValley", "Stardew Valley.exe"),
    "notepad":   ("start notepad",                  "notepad.exe"),
    "calculadora": ("start calc",                   "CalculatorApp.exe"),
    "obsidian":  ("start obsidian",                 "Obsidian.exe"),
    "vscode":    ("start code",                     "Code.exe"),
    # Configuración de Windows (store no la lista en español tampoco):
    "settings":  ("start ms-settings:",             "SystemSettings.exe"),
    "configuracion": ("start ms-settings:",         "SystemSettings.exe"),
    "ajustes":   ("start ms-settings:",             "SystemSettings.exe"),
}