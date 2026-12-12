# config.py - Central configuration for Jass v2.5
# Adjustable settings live here (API keys loaded from .env).

from pathlib import Path

# --- Paths ---
BASE_DIR = Path(__file__).resolve().parent          # Jassv2.5 folder
PROYECTOS_DIR = BASE_DIR.parent                     # Proyectos.py folder
MEMORIA_FILE = BASE_DIR / "memoria.json"            # Persistent memory
AUDIO_TMP = BASE_DIR / "tmp_audio"                  # Temp voice audio files

# --- Vault and second brain ---
VAULT_DIR = Path(r"C:\Users\aaron\Documents\AI")
SEGUNDO_CEREBRO_DIR = VAULT_DIR / "Segundo-Cerebro"


# --- Load .env (minimal parser) ---
def _cargar_env(ruta: Path) -> dict:
    """Read a simple .env file (key=value, # comments, no export)."""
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

# --- Brain (LLM) ---
GEMINI_API_KEY = _env.get("GEMINI_API_KEY", "")
OPENROUTER_API_KEY = _env.get("OPENROUTER_API_KEY", "")
DASHSCOPE_API_KEY = _env.get("DASHSCOPE_API_KEY", "")   # Qwen3-TTS voice API
LLM_API_KEY = GEMINI_API_KEY or OPENROUTER_API_KEY
LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
LLM_MODELO = "gemini-3.1-flash-lite"
LLM_TEMPERATURA = 0.3
TIEMPO_MAX_LLM = 60

# --- Memory ---
MEMORIA_MAX_ENTRADAS = 60
MEMORIA_CONTEXTO = 8
MEMORIA_MIN_PARA_RESUMIR = 30

# --- Voice (output) ---
VOZ_MOTOR = "edge"
VOZ_NOMBRE = "en-GB-RyanNeural"
VOZ_VELOCIDAD = "+15%"
VOZ_VOLUMEN = 0.7
HABLAR = True

# DashScope (Qwen3-TTS)
DASHSCOPE_URL = "https://dashscope-intl.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
DASHSCOPE_MODELO = "qwen3-tts-flash"
DASHSCOPE_VOZ = "Ryan"
DASHSCOPE_SAMPLE_RATE = 24000

# --- Ears (input) ---
IDIOMA_ESCUCHA = "es-MX"
SEGUNDOS_ESCUCHA = 0
SEGUNDOS_SILENCIO = 2
OIDOS_UMBRAL = 180
OIDOS_MARGEN = 140

# --- Control por voz: SILENCIO (standby) y APAGADO (ronda 26, 11/10/26) ---
# Orden de Aaron: "cuando le diga que guarde silencio o que se vaya, que no
# responda al micro hasta que diga de nuevo su nombre; y para apagarlo, que
# haya que decirle 'apágate' (ya no solo 'exit')."
SILENCIO_ACTIVADO = True            # False = desactivar el estado de silencio
# Frases que ACTIVAN el silencio. Se comparan DESPUÉS de normalizar (minúsculas,
# sin acentos, sin puntuación) y de quitar muletillas (jass/hey/oye/por favor),
# así que "Jass, guárdate en silencio" cuenta igual. Añade aquí tus variantes.
SILENCIO_ACTIVAR = (
    "silencio", "guarda silencio", "guardar silencio", "guarda te silencio",
    "guardate silencio", "guardate en silencio",
    "modo silencio", "ponte en silencio", "estate en silencio",
    "calla", "callate", "calla te", "silencio total",
    "vete", "vete a dormir", "a dormir", "duerme", "duermete",
    "estate quieto", "quieto", "modo espera",
    "silence", "be quiet", "shut up", "standby", "stand by",
    "go to sleep", "sleep",
)
# Nombre(s) que DESPIERTAN a Jass del silencio (basta decir su nombre).
# Ronda 32 (13/10/26): el reconocimiento de voz a veces transcribe "Jass" como
# "Jazz" u otras variantes, y entonces NO despertaba del modo silencio. Se
# aceptan los homófonos habituales (se comparan en minúsculas y sin acentos).
SILENCIO_DESPERTAR = ("jass", "jazz", "jas", "jhas", "jasz", "yass")
# Ronda 27.1 (11/10/26): al ENTRAR en silencio Jass NO debe responder por voz.
# Si le pides silencio y te contesta, no es silencio. Déjalo en False; ponlo en
# True si algún día prefieres que te confirme hablando.
SILENCIO_AVISAR = False
# Frases que lo APAGAN del todo (antes solo "exit"). Se comparan igual que las
# de silencio: minúsculas, sin acentos, sin muletillas. "apágate" -> "apagate".
SALIDA_ORDENES = (
    "apagate", "apaga te", "apagar", "apaga el sistema", "apagate el sistema",
    "shutdown", "shut down", "power off", "turn off", "power down",
    "salir", "exit", "quit", "termina", "terminar",
)

# --- Ojos (visión) ---
VISOR_ANCHO_MAX = 800              # Se reduce la captura a este ancho antes de enviarla
VISOR_QUALITY = 50                 # Calidad JPEG (menor = más rápido)

# --- Autoverificación visual (ronda 8, 19/09/26) ---
# Tras CADA acción de una secuencia, Jass captura la pantalla y pregunta al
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
    "abrir_busqueda",                     # ronda 25: abre el navegador rápido, sin verificar
    "consultar_notas", "guardar_nota",   # ronda 14: notas (no cambian pantalla)
    "recordar", "ver_agenda", "cancelar_recordatorio",  # ronda 28: agenda (no cambian pantalla)
    "brave_cdp",                         # ronda 16: controla su pestaña, no tu monitor
    "ejecutar_python", "consultar_scripts", "ver_ventanas",  # ronda 17: no cambian tu pantalla
    "leer_buzon", "responder_buzon", "proponer_copilot",        # ronda 18: buzón con Copilot
    "buscar_archivos",            # ronda 24: busca en discos, no cambia la pantalla
}

# --- Reintentos automáticos (ronda 10, 20/09/26) + método alternativo (ronda 12, 23/09/26) ---
# Ronda 10: cuando algo INTERFIERE con una acción (la verificación visual da
# PROBLEM o la herramienta devuelve un error), Jass la vuelve a intentar.
# Ronda 12: si falla 2 veces con el MISMO método, Jass cambia AUTOMÁTICAMENTE
# de método (otra herramienta u otra vía para la misma intención) — nunca más
# de REINTENTOS_MAX intentos con la misma manera de hacerlo.
REINTENTOS_MAX = 2              # máx. intentos con el MISMO método (1 = nunca reintentar)
REINTENTOS_ESPERA = 2.5         # pausa entre intentos (segundos)

# --- Autosave de sesión al segundo cerebro (ronda 15, 25/09/26) ---
# Cada N órdenes, Jass guarda un snapshot de la sesión del día en
# Segundo-Cerebro/ (nota sobrescrita, sin duplicar). Protege contra cortes:
# aunque el proceso muera a mitad del día, el vault conserva el registro.
AUTOSAVE_SESION_CADA = 5

# --- Brave en segundo plano / CDP (ronda 16, Fase A, 25/09/26) ---
# 'brave_cdp' controla un PERFIL SEPARADO de Brave por Chrome DevTools
# Protocol: navega, reproduce y lee páginas SIN robar el foco, mover el
# mouse ni tocar el teclado del usuario (Jass agente de 2.º plano, para
# cuando Aaron juega). No se usa el perfil normal del usuario a propósito.
CDP_PUERTO = 9222            # puerto local de depuración
CDP_PERFIL = BASE_DIR / "cdp_perfil"   # perfil dedicado (no toca el tuyo)

# --- Auto-programación (ronda 17, 25/09/26) ---
# 'ejecutar_python' le permite a Jass ESCRIBIRSE y EJECUTARSE su propio
# código para tareas únicas (y guardarlo). Esta carpeta es su MEMORIA DE
# SOLUCIONES: cada script ejecutado queda aquí, y 'consultar_scripts' le
# ayuda a reutilizar lo que ya aprendió en vez de re-inventarlo.
SCRIPTS_DIR = BASE_DIR / "scripts_generados"

# --- Buzón de colaboración Jass ↔ Copilot (ronda 18, 25/09/26) ---
# El asistente del vault (Copilot) y Jass trabajan juntos por un ARCHIVO
# COMPARTIDO: líneas de órdenes/resultados con formato fijo:
#   [pendiente] fecha | ID | para: jass|copilot | Orden
#   [hecho]     fecha | ID | para: jass|copilot | Orden | Respuesta
# Jass lee con 'leer_buzon', responde con 'responder_buzon' y deja
# tareas para Copilot con 'proponer_copilot'. Copilot (yo) escribe y lee
# el mismo archivo desde el vault.
BUZON_DIR = VAULT_DIR / "Jass-Copilot"
BUZON_FILE = BUZON_DIR / "Buzon.md"

# --- Resumen por voz de investigaciones (ronda 10, 20/09/26) ---
# Herramientas de INFORMACIÓN: cuando se usan, el resumen final hablado es un
# RESUMEN de lo encontrado (no solo "task finished, sir"). El cerebro
# condensa los resultados crudos en 2-3 frases que Jass dice en voz alta.
HERRAMIENTAS_INFO = {
    "buscar_web", "leer_url", "youtube_transcript", "leer_x", "leer_pdf",
    "investigar", "cageero_live", "ver_pantalla",
    "consultar_notas",   # ronda 14: resumen hablado de lo encontrado en notas
    "buscar_archivos",   # ronda 24: resumen hablado de lo que encontró en archivos
    "recordar",          # ronda 28: confirma por voz que apuntó el recordatorio
    "ver_agenda",        # ronda 28: lee la agenda en voz alta
}

# --- Búsqueda de archivos con AUTOCRÍTICA (ronda 24, 10/10/26) ---
# Cuando Aaron pide encontrar algo en SUS ARCHIVOS, 'buscar_archivos' hace
# una búsqueda REAL (por nombre, por 'texto:' contenido, por extensión) y
# devuelve SOLO rutas que existen — Jass nunca debe inventar una ruta.
# Después Jass se revisa a sí mismo en la consola ("no creo que sea aquí",
# "es sospechoso") y re-busca hasta BUSQUEDA_REVISIONES_MAX veces más con el
# resultado YA en mano (los pensamientos van SOLO a consola, no se hablan).
BUSQUEDA_REVISIONES_MAX = 2           # re-búsquedas de autocrítica tras la 1ª
BUSQUEDA_HABLAR_PENSAMIENTO = False   # True = además decir los [pienso] por voz
BUSQUEDA_RESULTADOS_MAX = 10          # máx. rutas devueltas por buscar_archivos
# Raíces donde buscar "mis archivos" (no escanea todo el disco):
BUSQUEDA_RAICES = [
    Path(r"C:\Users\aaron\Desktop"),
    Path(r"C:\Users\aaron\Documents"),
    Path(r"C:\Users\aaron\Downloads"),
    PROYECTOS_DIR,
    VAULT_DIR,
]

# --- Búsqueda web EN PANTALLA (ronda 25, 11/10/26) ---
# Cuando el jefe pide BUSCAR algo y VERLO en el navegador, Jass abre la página
# de resultados DIRECTO con PowerShell (manos.abrir_busqueda → Start-Process),
# sin scrapear (buscar_web) ni teclear con el teclado sintético. Es el camino
# RÁPIDO: un solo Start-Process y el navegador ya está pintando resultados.
# El {q} se sustituye por la consulta codificada (quote_plus).
BUSCADOR_URL = "https://duckduckgo.com/?q={q}"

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

# --- RECORDATORIOS Y AGENDA (ronda 28, 11/10/26) ---
# Orden de Aaron: "recuérdame X a las 6" — apuntar cosas y que Jass AVISE
# por voz cuando vencen, TAMBIÉN MIENTRAS JUEGO. El aviso es solo audio (TTS,
# sin robar foco, sin mover mouse/teclado), así que no interrumpe el juego.
# El hilo 'Anunciador' (recordatorios.py) revisa cada RECORDATORIOS_INTERVALO.
RECORDATORIOS_ACTIVADO = True       # kill-switch: False = no arranca el anunciador
RECORDATORIOS_FILE = BASE_DIR / "recordatorios.json"   # almacén persistente
RECORDATORIOS_INTERVALO = 15.0      # seg. entre revisiones del anunciador
RECORDATORIOS_LOG = BASE_DIR / "recordatorios.log"
RECORDATORIOS_VOZ = True            # True = avisa por voz (además de consola)
# Si el jefe pidió SILENCIO TOTAL (standby), ¿respetamos el silencio? True =
# el aviso se APLAZA y suena al despertar (recomendado). False = avisa igual.
RECORDATORIOS_RESPETAR_SILENCIO = True
# Recordatorios que vencieron hace MÁS de esto (p. ej. Jass estuvo apagado
# toda la noche) se dan por perdidos y NO se gritan: solo se registran.
RECORDATORIOS_VENTANA_ATRASO = 6 * 3600   # 6 horas

# --- EL PENSADOR (ronda 33, 18/10/26) ---
# Orden del supervisor: autonomía sobre PENSAR, ACTUAR y DECIDIR, sin funciones
# fijas por tarea — UNA sola entrada `pensar()` de la que Jass derive el uso de
# herramientas (un bucle ReAct). Ver Proyectos\Jass v2.5 - El Pensador (R33).
#
# Manos autónomas: NO (decisión del supervisor). PENSAMIENTO_VETO nunca se
# ejecuta en modo autónomo.
#
# Sobre presupuesto: el modelo es gratis, así que NO hay límite de coste. Lo que
# sí hay son límites de ESTABILIDAD, y son estos cuatro. Motivo real: la Ronda 23,
# en la que un bucle de fondo analizaba la pantalla cada ~5 s, se comió la cuota
# gratuita de Gemini y cerebro.pensar() empezó a fallar — Jass quedó mudo frente
# al chat. Gratis no es ilimitado.
PENSAMIENTO_ACTIVADO = True      # kill-switch: False = no arranca el pensador
PENSAMIENTO_MAX_PASOS = 6        # pasos (herramientas) por ciclo de pensamiento
PENSAMIENTO_COOLDOWN = 300.0     # seg. entre ciclos (5 min, del supervisor 18/10/26)
PENSAMIENTO_INTERVALO = 30.0     # seg. entre revisiones del hilo (barato, sin LLM)
PENSAMIENTO_LOG = BASE_DIR / "pensador.log"
# Modo silencio (standby): el silencio suprime la VOZ, no el PENSAMIENTO
# (decisión Ronda 33). True = sigue pensando mientras el jefe pidió silencio;
# False = también se calla el pensador.
PENSAMIENTO_EN_SILENCIO = True
# Disyuntiva (circuit breaker): si la API responde 429 / cuota / rate limit, el
# pensador se apaga SOLO y no vuelve hasta un 200 limpio. Es lo que faltó en la
# Ronda 23. False = reintenta igual (no recomendado).
PENSAMIENTO_DISYUNTIVA = True
# Herramientas del nivel "manos": jamás en un pensamiento autónomo. Solo con
# jefe despierto o con confirmación (_confirmacion_pendiente, Ronda 23.1).
PENSAMIENTO_VETO = (
    "abrir_app", "cerrar_app", "foco_ventana", "maximizar_ventana", "fullscreen",
    "escribir", "presionar", "spotify_buscar", "brave_cdp",
)
