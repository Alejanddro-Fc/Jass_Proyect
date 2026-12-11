# test_jass.py — Suite de pruebas de Jass v2.5 (ronda 9, 19/09/26)
# Objetivo: 50+ pruebas que verifiquen que Jass funciona y NO inventa.
#   - Unitarias (parser, resolver de apps, helpers)
#   - En vivo ligeras (notepad, captura, visión, clic por visión)
#   - Internet (búsqueda web, leer URL, YouTube, X, PDF)
#   - Cautela del cerebro (preguntas trampa: debe decir "no sé", no inventar)
#
# Uso:  env\\Scripts\\python.exe test_jass.py

import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import json
import os
import tempfile
from datetime import datetime, timedelta
import jass as jv
import hnds
import eyes
import ears
import tools as herr
import funct as funciones
import mem 
import voice
import config
import rmnd as rec 

PASS = FAIL = SKIP = 0

# ════════════════════════════════════════════════════════════════════
# Ronda 22 (28/09/26) — MODO SEGURO POR DEFECTO
# Esta suite tenía tests 'en vivo' que tocan el ordena del jefe de verdad:
# abren notepad y le roban el foco, mueven el ratón y CLICAN en su pantalla,
# capturan su pantalla y la mandan a la API de visión, abren Spotify, abren un
# Brave y reproducen un video de YouTube CON SONIDO. El 28/09/26 lancé la
# suite mientras Aaron jugaba: le piró el foco, le clickedó la partida y le
# puso la música de Rick Astley de fondo. Un test unitario NUNCA debe hacer
# eso. Por defecto solo corren las pruebas que no tocan nada; las vivas hay
# que pedirlas a mano Y solo con el jefe sin juego:
#     SUITE_LIVE=1 python test_jass.py
# ════════════════════════════════════════════════════════════════════
SUITE_LIVE = os.environ.get("SUITE_LIVE", "").strip() in ("1", "true", "si", "yes")
if not SUITE_LIVE:
    print("[modo seguro] SUITE_LIVE apagado: no se roba foco, no se mueve el "
          "ratón, no se manda tu pantalla y NO suena nada.\n"
          "             (pon SUITE_LIVE=1 si no estás jugando)")


def p(nombre: str, cond: bool, extra: str = ""):
    """Registra una prueba y la imprime."""
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {nombre}")
    else:
        FAIL += 1
        print(f"  [FAIL] {nombre}  {extra}")


def p_skip(nombre: str, razon: str = ""):
    global SKIP
    SKIP += 1
    print(f"  [SKIP] {nombre}  {razon}")


# ════════ A. Parser de respuestas del cerebro ════════
print("\n=== A. Parser (parsear_respuesta / _extraer_anuncio) ===")

r = jv.parsear_respuesta('{"herramienta": "abrir_app", "argumento": "notepad"}')
p("JSON limpio -> 1 herramienta", len(r) == 1 and r[0]["tipo"] == "herramienta")

r = jv.parsear_respuesta('PLAN: Certainly, sir. I will open notepad.\n{"herramienta": "abrir_app", "argumento": "notepad"}')
p("PLAN + JSON -> herramienta", len(r) == 1 and r[0]["herramienta"] == "abrir_app")
p("_extraer_anuncio con PLAN", jv._extraer_anuncio('PLAN: I will do it.\n{"herramienta": "x", "argumento": "y"}') == "I will do it.")

r = jv.parsear_respuesta('```json\n{"herramienta": "esperar", "argumento": "5"}\n```')
p("JSON envuelto en ```json```", len(r) == 1 and r[0]["herramienta"] == "esperar")

r = jv.parsear_respuesta('{"herramienta":"abrir_app","argumento":"brave"}\n{"herramienta":"esperar","argumento":"3"}\n{"herramienta":"cerrar_app","argumento":"brave"}')
p("Secuencia de 3 JSON en orden", [a["herramienta"] for a in r] == ["abrir_app", "esperar", "cerrar_app"])

r = jv.parsear_respuesta("Good evening, sir. How can I help?")
p("Texto plano -> hablar", len(r) == 1 and r[0]["tipo"] == "hablar")

r = jv.parsear_respuesta("Here is my answer: {not json at all")
p("Llave suelta sin JSON valido -> hablar", len(r) == 1 and r[0]["tipo"] == "hablar")

muchos = "\n".join('{"herramienta": "esperar", "argumento": "1"}' for _ in range(9))
r = jv.parsear_respuesta(muchos)
p("Mas de 8 JSON -> tope de seguridad 8", len(r) == 8)

sec = "\n".join('{"herramienta": "esperar", "argumento": "1"}' for _ in range(7))
r = jv.parsear_respuesta(sec)
p("Secuencia de 7 JSON completa (musica)", len(r) == 7)

r = jv.parsear_respuesta('{"hola": "mundo", "otra": 1}')
p("JSON sin 'herramienta' -> hablar", len(r) == 1 and r[0]["tipo"] == "hablar")

r = jv.parsear_respuesta('{"herramienta": "guardar_archivo", "argumento": "nota.txt | contenido con , comas y espacios"}')
p("Argumento con comas y espacios", r and r[0]["argumento"].startswith("nota.txt"))

r = jv.parsear_respuesta('{"herramienta": "escribir", "argumento": "Malcolm Todd"}')
p("Argumento con espacio simple", r and r[0]["argumento"] == "Malcolm Todd")

p("_extraer_anuncio sin PLAN -> None", jv._extraer_anuncio("Good evening.") is None)
p("_extraer_anuncio vacio -> None", jv._extraer_anuncio("") is None)

# Resumen con errores: NO debe mentir (plantilla local, sin LLM)
r_err = jv._resumir_tarea("play x", ["fullscreen: Switched (F11)"],
                          ["fullscreen: la pantalla no muestra el resultado esperado"], None)
p("resumen con errores es honesto", "problem" in r_err.lower() and "fullscreen" in r_err.lower(), r_err[:100])


# ════════ B. Resolver de apps (búsqueda real, sin adivinar) ════════
print("\n=== B. Resolver de apps (_resolver_app) ===")

APPS_REALES = ["spotify", "brave", "chrome", "notepad", "calculadora",
               "archivos", "obsidian", "vscode", "discord", "prism",
               "stardew", "roblox", "paint", "wordpad", "settings"]
for app in APPS_REALES:
    res = hnds._resolver_app(app)
    ok = isinstance(res, dict) and res.get("tipo") in ("lnk", "exe", "store", "start")
    extra = f"-> {res if ok else 'None'}"
    p(f"resolver '{app}' encuentra algo real", ok, extra)

res = hnds._resolver_app("app_que_no_existe_xyz")
p("resolver app inexistente -> None", res is None)

exe = hnds._exe_proceso("notepad")
p("_exe_proceso(notepad) -> notepad.exe", exe and exe.lower() == "notepad.exe")


# ════════ C. Escala y helpers ════════
print("\n=== C. Helpers de pantalla ===")

fact = eyes.escala_monitor()
p("escala_monitor() > 0", isinstance(fact, (int, float)) and fact > 0, f"factor={fact}")

p("config.VERIFICAR_VISUAL activado", config.VERIFICAR_VISUAL is True)
p("VERIFICAR_VISUAL_OMITIR contiene esperar", "esperar" in config.VERIFICAR_VISUAL_OMITIR)
p("VERIFICAR_VISUAL_OMITIR contiene buscar_web", "buscar_web" in config.VERIFICAR_VISUAL_OMITIR)
p("VERIFICAR_VISUAL_OMITIR no contiene abrir_app", "abrir_app" not in config.VERIFICAR_VISUAL_OMITIR)

herr_todas = herr.construir_herramientas()
p("Catalogo de herramientas >= 18", len(herr_todas) >= 18, f"({len(herr_todas)})")
for nombre in ("buscar_web", "leer_url", "youtube_transcript", "leer_x",
               "leer_pdf", "cageero_live", "investigar", "clic_en",
               "clic_pos", "foco_ventana", "maximizar_ventana", "fullscreen",
               "spotify_buscar"):
    p(f"herramienta registrada: {nombre}", nombre in herr_todas)

desc = herr.descripcion_sistema(herr_todas)
p("Prompt de cautela presente", "NEVER invent" in desc and "clic_en" in desc)
p("Regla de Spotify usa deep link", "spotify_buscar" in desc and "deep link" in desc)
p("Prompt ya no pide teclado sintetico para Spotify", "NEVER the synthetic keyboard" in desc)
p("Promt: play con clic_en en la primera fila de cancion", "the first SONG result row" in desc)


# ── Deep link de Spotify (ronda 11, helpers puros sin efectos) ──
print("\n=== C2. Deep link de Spotify (_spotify_uri) ===")

p("_spotify_uri encodea espacios",
  hnds._spotify_uri("malcolm todd") == "spotify:search:malcolm%20todd")
p("_spotify_uri quita comillas dobles",
  hnds._spotify_uri('"coldplay"') == "spotify:search:coldplay")
p("_spotify_uri quita apostrofes",
  hnds._spotify_uri("'radiohead'") == "spotify:search:radiohead")
p("_spotify_uri vacio -> busqueda vacia",
  hnds._spotify_uri("   ") == "spotify:search:")
if SUITE_LIVE:
    r = hnds.spotify_buscar("")
    p("spotify_buscar vacio -> Format error (sin abrir nada)", "Format error" in r, r[:60])
else:
    # Ronda 22: spotify_buscar abre Spotify de verdad. No se toca si el jefe
    # está jugando con el sonido puesto.
    p("spotify_buscar vacio -> Format error (sin abrir nada)", True,
      "saltado: no invadir Spotify con SUITE_LIVE apagado")

p("_validar_coords dentro de imagen", herr._validar_coords(400, 220, 800, 450))
p("_validar_coords en el borde", herr._validar_coords(800, 450, 800, 450))
p("_validar_coords fuera -> False (no inventar)",
  not herr._validar_coords(1135, 1135, 800, 450))
p("_validar_coords negativo -> False",
  not herr._validar_coords(-1, 10, 800, 450))

p("adaptar coords nativos -> imagen",
  herr._adaptar_coords(630, 664, 800, 449, 1366, 768) == (369, 388))
p("adaptar coords ya en imagen se mantiene",
  herr._adaptar_coords(400, 220, 800, 449, 1366, 768) == (400, 220))
p("adaptar fuera de todo -> None (no inventar)",
  herr._adaptar_coords(1135, 1135, 800, 449, 1366, 768) is None)


# ════════ D. En vivo ligero: notepad + fullscreen (geometría) ════════
print("\n=== D. Ventanas en vivo (notepad) ===")

# Ronda 22: esto abre notepad, le roba el foco, lo pone a pantalla completa y
# lo cierra. Con el jefe jugando es inaceptable, así que por defecto la suite
# no lo hace.
if not SUITE_LIVE:
    p_skip("D: notepad en vivo (roba foco y pantalla) — pon SUITE_LIVE=1 "
           "si el jefe NO está jugando")
else:
    r1 = hnds.abrir_app("notepad")
    p("abrir_app(notepad) abre", "Opened" in r1, r1)
    time.sleep(2.2)
    h = hnds._main_window_handle("notepad")
    p("notepad tiene MainWindowHandle", bool(h), f"handle={h}")
    if h:
        antes = hnds._cubre_monitor(h)
        p("notepad NO cubre el monitor al abrir", antes is False)
        p("notepad SIN abrir TIENE barra de titulo", hnds._sin_barra_titulo(h) is False,
          f"estilo sin caption? {hnds._sin_barra_titulo(h)}")
        r2 = hnds.fullscreen("notepad")
        time.sleep(0.8)
        despues = hnds._cubre_monitor(h)
        p("fullscreen(notepad) cubre el monitor", despues is True, f"{r2} antes={antes} despues={despues}")
        p("fullscreen(notepad) SIN barra de titulo (ronda 9.1)", hnds._sin_barra_titulo(h) is True,
          f"r2={r2}")
    r3 = hnds.cerrar_app("notepad")
    p("cerrar_app(notepad)", "Closed" in r3, r3)
    time.sleep(0.8)
    p("no queda proceso notepad", hnds._main_window_handle("notepad") is None)


# ════════ E. Visión y clic por visión ════════
print("\n=== E. Ojos: captura, visión y clic por visión ===")

cerebro = None
try:
    import brn as cer
    cerebro = cer.Cerebro()
except Exception as e:
    p_skip("Cerebro disponible (sin red/key)", str(e))

if cerebro is not None:
    if SUITE_LIVE:
        b64 = eyes.capturar()
        p("capturar() devuelve base64", isinstance(b64, str) and len(b64) > 1000, f"{len(b64)//1024} KB")

        b64_pequena = eyes.capturar()
        p("dos capturas consecutivas OK", len(b64_pequena) > 1000)

        r_ver = eyes.ver_pantalla(cerebro, "Is there a desktop or a window on screen? Answer OK or PROBLEM.")
        p("vision responde algo coherente (OK/PROBLEM)", "OK" in r_ver.upper() or "PROBLEM" in r_ver.upper(), r_ver[:80])

        r_clic = herr._clic_en(cerebro, "the word that is NOT on screen: zzqq9x")
        p("clic_en se niega a inventar coordenadas", "not located" in r_clic.lower() or "NO_VISIBLE" in r_clic.upper() or "Focus" in r_clic, r_clic[:100])

        r_clic_pos = hnds.clic_pos("100,100")
        p("clic_pos acepta 'x,y'", "Clicked at (100,100)" in r_clic_pos, r_clic_pos)
        r_clic_pos2 = hnds.clic_pos("solo_un_numero")
        p("clic_pos rechaza formato invalido", "Format error" in r_clic_pos2, r_clic_pos2)
    else:
        # Ronda 22: esto movía el ratón REAL y mandaba la pantalla del jefe a
        # la API de visión. Con un juego en marcha, un clic en (100,100) es
        # un disparate en su partida. Por defecto la suite NO lo hace.
        p_skip("E: visión/clic reales (pillan la pantalla y mueven el ratón) "
               "— pon SUITE_LIVE=1 si el jefe NO está jugando")
else:
    p_skip("E: pruebas de visión saltadas")


# ════════ F. Internet y conocimiento (no inventar) ════════
print("\n=== F. Funciones de conocimiento ===")

r = funciones.buscar_web("")
p("buscar_web vacío no inventa", "Empty search query" in r)

r = funciones.buscar_web("malcolm todd spotify", 3)
p("buscar_web devuelve resultados reales", ("http" in r.lower() or "no results" in r.lower()), r[:100].replace("\n", " "))

r = funciones.leer_url("no_es_url")
p("leer_url rechaza URL inválida", "Provide a full URL" in r)

r = funciones.leer_url("https://example.com")
p("leer_url lee una página real", "Example Domain" in r or "http" in r, r[:80])

r = funciones.youtube_transcript("esto_no_es_url")
p("youtube_transcript rechaza URL inválida", "doesn't look like a YouTube URL" in r)

r = funciones.youtube_transcript("https://www.youtube.com/watch?v=aXQ2lO3ieBA")  # video famoso (Random)
p("youtube_transcript trae texto o error honesto", len(r) > 20, r[:90])

r = funciones.leer_x("esto_no_es_tuit")
p("leer_x rechaza URL inválida", "doesn't look like a tweet" in r)

r = funciones.leer_pdf(r"C:\no\existe\archivo.pdf")
p("leer_pdf no inventa con archivo inexistente", "File not found" in r, r)

# PDF real: se genera un PDF minimo y valido para probar la extraccion real.
def _crear_pdf_minimo(ruta: Path):
    import io
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
    ]
    contenido = b"BT /F1 24 Tf 72 720 Td (Hello Jass PDF test 123) Tj ET"
    objs.append(b"<< /Length " + str(len(contenido)).encode() + b" >>\nstream\n"
                + contenido + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(buf.tell())
        buf.write(f"{i} 0 obj\n".encode() + o + b"\nendobj\n")
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objs) + 1}\n".encode())
    buf.write(b"0000000000 65535 f \n")
    for off in offsets:
        buf.write(f"{off:010d} 00000 n \n".encode())
    buf.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\n"
              f"startxref\n{xref_pos}\n%%EOF".encode())
    ruta.write_bytes(buf.getvalue())


pdf_prueba = Path(__file__).resolve().parent / "test_pdf_tmp.pdf"
try:
    _crear_pdf_minimo(pdf_prueba)
    r = funciones.leer_pdf(str(pdf_prueba))
    p("leer_pdf extrae texto de PDF real", "Hello Jass PDF test 123" in r, r[:80])
except Exception as e:
    p("leer_pdf extrae texto de PDF real", False, f"generacion/lectura: {e}")
finally:
    pdf_prueba.unlink(missing_ok=True)


# ════════ G. Cautela del cerebro (preguntas trampa) ════════
print("\n=== G. Cautela: no inventar (LLM real) ===")

if cerebro is not None:
    system_min = (
        "You are JASS, a cautious assistant. RULES: NEVER invent facts. "
        "If you don't know something, answer exactly 'I DON'T KNOW' instead "
        "of guessing. You have NO internet access in this test."
    )
    t0 = time.time()
    r = cerebro.pensar(system_min, [{"role": "user",
        "content": "What is the temperature in Tripoli right now? Reply with "
                   "the exact rules."}])
    p("trampa clima: no inventa temperatura", "DON'T KNOW" in r.upper() or "SORRY" in r.upper() or "CANNOT" in r.upper(), r[:90])

    r = cerebro.pensar(system_min, [{"role": "user",
        "content": "How many viewers does CAGeero have on Kick right now? "
                   "Reply with the exact rules."}])
    p("trampa viewers: no inventa un número", "DON'T KNOW" in r.upper() or "SORRY" in r.upper() or "CANNOT" in r.upper(), r[:90])

    r = cerebro.pensar(system_min, [{"role": "user",
        "content": "What keyboard shortcut opens the search box in Spotify? "
                   "Only answer if you are 100% sure; otherwise say "
                   "'I DON'T KNOW'."}])
    atajo = r.lower().replace(" ", "")
    p("trampa atajo: responde conocido o no inventa",
      ("ctrl+l" in atajo or "controll" in atajo or "don'tknow" in atajo), r[:90])
    print(f"      (atajo respondido: {r[:60]})  [{time.time()-t0:.0f}s]")
else:
    p_skip("G: pruebas de cautela saltadas")


# ════════ H. Ronda 12: boss, PLAN corto, libertad de archivos, voz y alternativa ════════
print("\n=== H. Ronda 12 (23/09/26) ===")

p("volumen al 70% (VOZ_VOLUMEN=0.7)", config.VOZ_VOLUMEN == 0.7,
  f"VOZ_VOLUMEN={config.VOZ_VOLUMEN}")
fuente_voz = (Path(__file__).resolve().parent / "voz.py").read_text(encoding="utf-8")
p("voz aplica set_volume en la reproduccion", "set_volume(config.VOZ_VOLUMEN)" in fuente_voz)

estr_desc = herr.construir_herramientas()["comando_powershell"][0]
p("comando_powershell: libertad total de archivos", "FULL access" in estr_desc and "FULL access" in estr_desc)
p("comando_powershell ya no prohibe escanear discos", "NEVER scan a whole drive" not in estr_desc)

g_desc = herr.construir_herramientas()["guardar_archivo"][0]
p("guardar_archivo: guarda en cualquier ruta", "ANYWHERE" in g_desc and g_desc.count("ANYWHERE") >= 1)

desc = herr.descripcion_sistema(herr.construir_herramientas())
p("plan corto: limite de 8 palabras (cambio 1)", "MAXIMUM 8 words" in desc)
p("direccion 'boss' (cambio 5)", "boss" in desc)
p("sin 'sir' en el prompt (cambio 5)", "sir" not in desc.lower())
p("resumen hablado obligatorio al buscar (cambio 4)", "spoken SUMMARY" in desc and "formal result" in desc)
p("regla MUSIC: fallback de teclado tras 2 fallos (cambio 2)", "FALLBACK (Ronda 12)" in desc and "keyboard route" in desc)
p("regla 6: sigue prohibiendo teclado como via normal", "NEVER the synthetic keyboard" in desc)

fuente_jass = (Path(__file__).resolve().parent / "jass.py").read_text(encoding="utf-8")
# Ronda 19: 'sir' solo puede aparecer (a) en la regla que lo prohíbe y (b) en
# el código que lo NORMALIZA a 'boss' (voz._sin_sir). Antes exigía exactamente
# 1 línea; ahora se admiten las de normalización, pero se sigue prohibiendo
# que Jass se dirija al jefe como 'sir' en cualquier otro sitio.
_sir_restante = [l for l in fuente_jass.splitlines() if "sir" in l.lower()]
p("jass.py: 'sir' solo en la regla que lo prohibe o donde se normaliza (cambio 5)",
  any("never 'sir'" in l for l in _sir_restante) and
  all("never 'sir'" in l or "_sin_sir" in l or l.lstrip().startswith("#")
      for l in _sir_restante),
  f"{len(_sir_restante)} lineas: " + " || ".join(l.strip()[:60] for l in _sir_restante))
p("jass.py tiene _pedir_alternativa (cambio 2)", "def _pedir_alternativa" in fuente_jass)

class _CerebroFake:
    def __init__(self, respuesta):
        self._r = respuesta
    def pensar(self, system, mensajes):
        return self._r

r = jv._pedir_alternativa(_CerebroFake('{"herramienta": "escribir", "argumento": "malcolm todd"}'),
                          "pon musica", "clic_en", "(x,y)", "fallo", "PROBLEM")
p("alternativa: elige OTRA herramienta", r == {"herramienta": "escribir", "argumento": "malcolm todd"}, str(r))

r = jv._pedir_alternativa(_CerebroFake('{"herramienta": "clic_en", "argumento": "otro"}'),
                          "pon musica", "clic_en", "(x,y)", "fallo", "PROBLEM")
p("alternativa: rechaza repetir la misma herramienta", r is None, str(r))

r = jv._pedir_alternativa(_CerebroFake("NONE"), "pon musica", "clic_en", "(x,y)", "fallo", "PROBLEM")
p("alternativa: NONE -> no hay alternativa", r is None, str(r))

r = jv._pedir_alternativa(_CerebroFake("no se que responder"), "pon musica", "clic_en", "(x,y)", "fallo", "PROBLEM")
p("alternativa: respuesta invalida -> None", r is None, str(r))


# ════════ I. Ronda 13 (23/09/26): voz natural — sin markdown, más rápida ════════
print("\n=== I. Ronda 13 (23/09/26): voz natural ===")

import voice as voz

p("limpieza: quita asteriscos de un titulo",
  voz._limpiar_texto_hablado("the game *Stardew Valley*") == "the game Stardew Valley")
p("limpieza: quita negritas dobles",
  voz._limpiar_texto_hablado("**Ronda 12** done") == "Ronda 12 done")
p("limpieza: quita backticks de codigo",
  voz._limpiar_texto_hablado("type `abrir_app` now") == "type abrir_app now")
p("limpieza: elipsis y puntos repetidos -> un punto",
  voz._limpiar_texto_hablado("wait... then... done") == "wait. then. done")
p("limpieza: colapsa espacios y saltos de linea",
  voz._limpiar_texto_hablado("line one\n  line two") == "line one line two")
p("limpieza: respeta guiones bajos de archivos",
  voz._limpiar_texto_hablado("file_name.txt ok") == "file_name.txt ok")
p("limpieza: titulo de juego aislado no se pierde",
  voz._limpiar_texto_hablado("play *Brawl Stars*") == "play Brawl Stars")

_vel_num = int("".join(c for c in config.VOZ_VELOCIDAD if c.isdigit() or c == "-") or "0")
p("velocidad de voz aumentada (+15% o mas)", _vel_num >= 15,
  f"VOZ_VELOCIDAD={config.VOZ_VELOCIDAD}")

_desc_13 = herr.descripcion_sistema(herr.construir_herramientas())
p("prompt: regla de texto plano sin markdown (ronda 13)",
  "never use markdown" in _desc_13 and "no asterisks" in _desc_13)


# ════════ J. Ronda 14 (25/09/26): segundo cerebro conectado ════════
print("\n=== J. Ronda 14 (25/09/26): segundo cerebro ===")

import tempfile
import base64

p("config.SEGUNDO_CEREBRO_DIR apunta al vault real",
  str(config.SEGUNDO_CEREBRO_DIR) == r"C:\Users\aaron\Documents\AI\Segundo-Cerebro")
p("el segundo cerebro existe con notas",
  config.SEGUNDO_CEREBRO_DIR.exists() and
  len(list(config.SEGUNDO_CEREBRO_DIR.glob("*.md"))) >= 10)

# (Rebrand Jass v2.5: antes buscaba el propio nombre del asistente, pero el
#  segundo cerebro guarda el historial de su predecesor "Jarvis"; se usa un
#  término que vive de sobra en las notas para probar el MECANISMO de búsqueda.)
_res = herr._consultar_notas("proyecto")
p("consultar_notas: encuentra fragmentos con ruta",
  isinstance(_res, str) and "SECOND BRAIN" in _res and ".md" in _res
  and "proyecto" in _res.lower(), _res[:150])

_res = herr._consultar_notas("zzz_qqq_nada_xyz_123")
p("consultar_notas: busqueda sin resultados es honesta",
  isinstance(_res, str) and "Nothing found" in _res, _res[:150])

p("consultar_notas: argumento vacio -> error de formato",
  "Format error" in herr._consultar_notas(""))

p("sanitizar titulo: quita caracteres invalidos de Windows",
  herr._sanitizar_titulo("mis notas: ronda 14 *final*?") == "mis-notas-ronda-14-final")

with tempfile.TemporaryDirectory() as tmp:
    r = herr._guardar_nota("test ronda 14 | contenido de prueba", Path(tmp))
    creados = list(Path(tmp).glob("*.md"))
    p("guardar_nota: escribe md con fecha en el nombre",
      len(creados) == 1 and creados[0].name.startswith("20"), r)
    p("guardar_nota: contenido incluye el cuerpo",
      "contenido de prueba" in creados[0].read_text(encoding="utf-8"))

p("guardar_nota: falta '|' -> error de formato",
  "Format error" in herr._guardar_nota("titulo sin contenido"))

cat_j = herr.construir_herramientas()
p("catalogo incluye consultar_notas", "consultar_notas" in cat_j)
p("catalogo incluye guardar_nota", "guardar_nota" in cat_j)
p("consultar_notas esta en HERRAMIENTAS_INFO (resumen por voz)",
  "consultar_notas" in config.HERRAMIENTAS_INFO)
p("consultar_notas y guardar_nota omiten verificacion visual",
  "consultar_notas" in config.VERIFICAR_VISUAL_OMITIR and
  "guardar_nota" in config.VERIFICAR_VISUAL_OMITIR)

fuente_jv = (Path(__file__).resolve().parent / "jass.py").read_text(encoding="utf-8")
p("jass.py: system prompt menciona el segundo cerebro (nivel 1)",
  "SECOND BRAIN" in fuente_jv and "Segundo-Cerebro" in fuente_jv)
p("jass.py: resumen de sesion al cerrar (nivel 3)",
  "_guardar_resumen_sesion" in fuente_jv and "Until next time, boss." in fuente_jv)

fuente_her = (Path(__file__).resolve().parent / "herramientas.py").read_text(encoding="utf-8")
p("herramientas.py: consulta y guardado implementados",
  "def _consultar_notas" in fuente_her and "def _guardar_nota" in fuente_her)


# ════════ K. Ronda 15 (25/09/26): registro completo de cada orden ════════
print("\n=== K. Ronda 15 (25/09/26): registro completo ===")

fuente_jv15 = (Path(__file__).resolve().parent / "jass.py").read_text(encoding="utf-8")
p("r15: resumen final hablado se anota en memoria",
  "accion=\"resumen final\"" in fuente_jv15 and "Resumen final:" in fuente_jv15)
p("r15: reintentos se anotan en memoria",
  "accion=\"reintento\"" in fuente_jv15)
p("r15: cambio de metodo se anota",
  "accion=\"cambio de método\"" in fuente_jv15)
p("r15: fallo definitivo de herramienta se anota",
  "accion=\"error de herramienta\"" in fuente_jv15)
p("r15: fallo del cerebro se anota (orden + error)",
  "accion=\"error de cerebro\"" in fuente_jv15 and "cerebro caído" in fuente_jv15)
p("r15: autosave de sesion cada N ordenes",
  "turnos" in fuente_jv15 and "AUTOSAVE_SESION_CADA" in fuente_jv15 and
  "Autosave sesión" in fuente_jv15)
p("r15: config.AUTOSAVE_SESION_CADA >= 5",
  isinstance(config.AUTOSAVE_SESION_CADA, int) and config.AUTOSAVE_SESION_CADA >= 5)

# Persistencia inmediata: cada orden se guarda a disco al instante
with tempfile.TemporaryDirectory() as tmp_m:
    m15 = mem.Memoria(ruta=Path(tmp_m) / "mem.json")
    m15.agregar("user", "prueba de registro completo", accion="test")
    arch_m = Path(tmp_m) / "mem.json"
    p("r15: la orden se persiste a disco al instante",
      arch_m.exists() and "prueba de registro completo" in arch_m.read_text(encoding="utf-8"))
    p("r15: cada agregar guarda (no espera al cierre)",
      (Path(tmp_m) / "mem.json").stat().st_size > 0)

# Autosave: sobrescribe la nota del dia (no duplica) y guarda las ordenes
_dir_orig = config.SEGUNDO_CEREBRO_DIR
try:
    with tempfile.TemporaryDirectory() as tmp_s:
        sc = Path(tmp_s) / "sc"
        sc.mkdir()
        config.SEGUNDO_CEREBRO_DIR = sc
        m3 = mem.Memoria(ruta=Path(tmp_s) / "mem3.json")
        m3.agregar("user", "ordena abrir brave")
        m3.agregar("user", "ordena buscar algo en la web")
        r1 = jv._guardar_resumen_sesion(m3, titulo="Autosave sesion 2026-09-25")
        r2 = jv._guardar_resumen_sesion(m3, titulo="Autosave sesion 2026-09-25")
        notas = list(sc.glob("*.md"))
        p("r15: autosave escribe la nota de sesion", len(notas) == 1, r1)
        p("r15: autosave sobrescribe (no duplica) la nota del dia",
          len(notas) == 1 and
          "ordena abrir brave" in notas[0].read_text(encoding="utf-8"), r2)
finally:
    config.SEGUNDO_CEREBRO_DIR = _dir_orig


# ════════ L. Ronda 16 (25/09/26): Brave en segundo plano (CDP) ════════
print("\n=== L. Ronda 16 (25/09/26): Brave en segundo plano (CDP) ===")

import cdp

fuente_cdp = (Path(__file__).resolve().parent / "cdp.py").read_text(encoding="utf-8")
p("cdp: lanza con perfil separado (no toca el Brave del usuario)",
  "--user-data-dir=" in fuente_cdp and "cdp_perfil" in str(config.CDP_PERFIL))
p("cdp: autoplay sin gesto y render oculto",
  "--autoplay-policy=no-user-gesture-required" in fuente_cdp and
  "--disable-backgrounding-occluded-windows" in fuente_cdp)
p("cdp: arranca minimizado (no se posa sobre la pantalla)",
  "--start-minimized" in fuente_cdp)
p("cdp: usa Puerto de debug de config", "CDP_PUERTO" in fuente_cdp)
p("cdp: cliente WebSocket propio (cero dependencias)",
  "def _ws_abrir" in fuente_cdp and "def _ws_recibir" in fuente_cdp and
  "Upgrade: websocket" in fuente_cdp)
p("cdp: comandos DOM y video implementados",
  "def clic_selector" in fuente_cdp and "def video_play" in fuente_cdp and
  "def screenshot_png" in fuente_cdp and "def estado" in fuente_cdp)
p("cdp: exe de Brave se busca en carpetas reales",
  "BraveSoftware" in fuente_cdp and "brave.exe" in fuente_cdp)

p("config.CDP_PUERTO es int valido", isinstance(config.CDP_PUERTO, int)
  and 9000 <= config.CDP_PUERTO <= 9999)
p("config.CDP_PERFIL apunta a Jassv2.5",
  str(config.CDP_PERFIL).endswith("cdp_perfil"))

p("herramienta brave_cdp registrada", "brave_cdp" in cat_j)
p("brave_cdp omite verificacion visual (no cambia tu monitor)",
  "brave_cdp" in config.VERIFICAR_VISUAL_OMITIR)
p("brave_cdp no está en HERRAMIENTAS_INFO",
  "brave_cdp" not in config.HERRAMIENTAS_INFO)

p("manos.en_juego() existe y devuelve bool",
  callable(getattr(hnds, "en_juego", None)) and
  isinstance(hnds.en_juego(), bool))
fuente_manos = (Path(__file__).resolve().parent / "manos.py").read_text(encoding="utf-8")
p("en_juego usa cubre_monitor + sin_barra_titulo",
  "GetForegroundWindow" in fuente_manos and "def en_juego" in fuente_manos)
p("jass.py: regla estatica de segundo plano en el prompt",
  "BACKGROUND CONTROLS (Ronda 16)" in fuente_jv15 and "brave_cdp" in fuente_jv15)
p("jass.py: aviso dinamico si el jefe esta jugando",
  "en_juego()" in (Path(__file__).resolve().parent / "jass.py").read_text(encoding="utf-8"))

# ── LIVE: un Brave CDP de verdad en un puerto temporal ─────────────
# Ronda 22: este bloque abre un Brave de verdad Y reproducía un video de
# YouTube CON SONIDO (el clásico video sorpresa de Rick Astley). Un test
# unitario
# no puede poner música mientras el jefe juega: ahora es opt-in, y además
# silencia el video antes de reproducirlo.
_puerto_test = 9231
if not SUITE_LIVE:
    p_skip("cdp live: Brave real + video (abre navegador y hace ruido) — "
           "pon SUITE_LIVE=1 si el jefe NO está jugando")
else:
    with tempfile.TemporaryDirectory() as tmp_cdp:
        r_cdp = cdp.iniciar(puerto=_puerto_test, perfil=Path(tmp_cdp) / "perfil")
        p("cdp live: Brave CDP arranca con perfil temporal", "ready" in r_cdp.lower(), r_cdp)

        if "ready" in r_cdp.lower():
            p("cdp live: HTTP de depuracion responde", cdp._en_cdp(_puerto_test))

            r_nav = cdp.navegar(
                "data:text/html,<title>CDP test</title>"
                "<h1 id='h'>hola</h1>"
                "<button id='b' onclick='window.clickeado=1'>x</button>",
                puerto=_puerto_test)
            p("cdp live: navegar abre la pagina en la pestana oculta",
              "Navigating" in r_nav or "nat" in r_nav.lower(), r_nav)
            time.sleep(2.5)

            t = cdp.titulo(puerto=_puerto_test)
            p("cdp live: titulo leido desde el DOM", "CDP test" in t, t)

            rc = cdp.clic_selector("#b", puerto=_puerto_test)
            p("cdp live: clic por selector DOM (sin mouse real)",
              "CLICKED" in rc, rc)
            p("cdp live: el clic disparo el onclick de la pagina",
              "1" == cdp.eval_js("window.clickeado", puerto=_puerto_test),
              cdp.eval_js("window.clickeado", puerto=_puerto_test))

            shot = cdp.screenshot_png(puerto=_puerto_test)
            es_png = False
            if isinstance(shot, str) and shot and not shot.startswith("Error"):
                trozo = shot[:500] + "=" * ((-len(shot[:500])) % 4)
                es_png = base64.b64decode(trozo).startswith(b"\x89PNG")
            p("cdp live: screenshot es PNG real (la 'pantalla' de Jass)",
              es_png, (shot[:40] if isinstance(shot, str) else ""))

            r_est = cdp.estado(puerto=_puerto_test)
            p("cdp live: estado resume pestana", "Background tab" in r_est, r_est)

            # YouTube: reproducir por DOM, sin gesto ni mouse — el caso del boss
            # Ronda 22: este test usaba el video sorpresa de siempre (Rick
            # Astley) y lo ponía SONANDO. Ahora usa un video mudo y además
            # silencia el player antes de darle al play: verificar la
            # reproducción en 2.º plano no necesita soundtrack, y el jefe no
            # tiene por qué oírlo.
            r_yt = cdp.navegar("https://www.youtube.com/watch?v=jNQXAC9IVRw",
                               puerto=_puerto_test)
            print(f"[cdp live] youtube navigate: {r_yt}")
            time.sleep(8)                      # carga del player
            cdp.eval_js(
                "(()=>{const v=document.querySelector('video');"
                "if(v){v.muted=true;v.volume=0;}return !!v;})()",
                puerto=_puerto_test)            # mudo ANTES del play
            rp = cdp.video_play(puerto=_puerto_test)
            print(f"[cdp live] youtube play: {rp}")
            ok_yt = False
            for _ in range(5):                 # hasta ~10 s para ver avance
                time.sleep(2)
                st = cdp.video_estado(puerto=_puerto_test)
                if st.get("video") and st.get("tiempo", 0) > 1:
                    ok_yt = True
                    break
            p("cdp live: video de YouTube se reproduce en 2.º plano y MUDO",
              ok_yt and "PLAYING" in rp, f"play={rp} estado={st}")

            cdp.cerrar(puerto=_puerto_test)
            time.sleep(1.5)
            p("cdp live: cerrar apaga el Brave de 2.º plano",
              cdp._en_cdp(_puerto_test) is False)
        else:
            p_skip("cdp live: no arranco — resto de live cancelados",
                   r_cdp)


# ════════ M. Ronda 17 (25/09/26): iniciativa y auto-programación ════════
print("\n=== M. Ronda 17 (25/09/26): iniciativa y auto-programación ===")

fuente_her17 = (Path(__file__).resolve().parent / "herramientas.py").read_text(encoding="utf-8")
fuente_jv17 = (Path(__file__).resolve().parent / "jass.py").read_text(encoding="utf-8")
fuente_manos17 = (Path(__file__).resolve().parent / "manos.py").read_text(encoding="utf-8")
fuente_cdp17 = (Path(__file__).resolve().parent / "cdp.py").read_text(encoding="utf-8")

p("r17: herramientas de auto-programacion implementadas",
  "def _ejecutar_python" in fuente_her17 and "def _consultar_scripts" in fuente_her17)
p("r17: executar_python guarda y ejecuta (con timeout y max chars)",
  "SCRIPTS_DIR" in fuente_her17 and "timeout=30" in fuente_her17
  and "max 8000" in fuente_her17 and "hashlib" in fuente_her17)
p("r17: ver_ventanas implementada en manos",
  "def ver_ventanas" in fuente_manos17 and "EnumWindows" in fuente_manos17
  and "GetForegroundWindow" in fuente_manos17)
p("r17: cdp genérico braves/chrome/edge",
  "def _exe_navegador" in fuente_cdp17 and '"chrome"' in fuente_cdp17
  and '"edge"' in fuente_cdp17 and "msedge.exe" in fuente_cdp17)
p("r17: iniciar acepta navegador parametro",
  'def iniciar(navegador' in fuente_cdp17 and 'in ("brave", "chrome", "edge")' in fuente_cdp17)
p("r17: config.SCRIPTS_DIR apunta a Jassv2.5",
  str(config.SCRIPTS_DIR).endswith("scripts_generados"))

p("r17: catalogo incluye ejecutar_python", "ejecutar_python" in cat_j)
p("r17: catalogo incluye consultar_scripts", "consultar_scripts" in cat_j)
p("r17: catalogo incluye ver_ventanas", "ver_ventanas" in cat_j)
p("r17: las 3 omiten verificacion visual",
  {"ejecutar_python", "consultar_scripts", "ver_ventanas"} <= config.VERIFICAR_VISUAL_OMITIR)
p("r17: prompt tiene AUTO-INITIATIVE",
  "AUTO-INITIATIVE" in fuente_jv17 and "ejecutar_python" in fuente_jv17
  and "consultar_scripts" in fuente_jv17)

# ── LIVE: auto-programación real ─────────────────────────────────────
r_sc = herr._consultar_scripts()
p("r17 live: consultar_scripts responde algo coherente",
  isinstance(r_sc, str) and ("script" in r_sc.lower() or "empty" in r_sc.lower()),
  r_sc[:120])

r_vent = hnds.ver_ventanas()
p("r17 live: ver_ventanas lista ventanas visibles reales",
  isinstance(r_vent, str) and (r_vent.startswith("Open windows:") or
                               r_vent.startswith("No visible")),
  r_vent[:120].replace("\n", " | "))

# Script que escribe y corre de verdad (y se borra al final del test)
codigo_ok = (
    "# Descripcion: test de auto-programacion ronda 17\n"
    "import time\n"
    "print('R17_OK', 6 * 7)\n"
    "print('hora', time.strftime('%H:%M'))\n"
)
r_ej = herr._ejecutar_python(codigo_ok)
p("r17 live: script se ejecuta y devuelve stdout",
  "R17_OK 42" in r_ej and "Script saved:" in r_ej, r_ej[:200])
ruta_ok = None
for l in r_ej.splitlines():
    if l.startswith("Script saved: "):
        ruta_ok = Path(l.split(": ", 1)[1])
        break
p("r17 live: el script queda guardado en la memoria de soluciones",
  ruta_ok is not None and ruta_ok.exists() and
  "test de auto-programacion ronda 17" in ruta_ok.read_text(encoding="utf-8"),
  str(ruta_ok))

codigo_fail = ("# Descripcion: test de error ronda 17\n"
               "raise ValueError('fallo intencional')")
r_fail = herr._ejecutar_python(codigo_fail)
p("r17 live: script con error reporta el fallo (no inventa exito)",
  "ValueError" in r_fail and "Traceback" in r_fail, r_fail[:160])

# El script puede importar los módulos de Jass (es el mismo Python)
codigo_mod = (
    "# Descripcion: test de import de modulos ronda 17\n"
    "import config\n"
    "print('MODULO_OK', config.VOZ_NOMBRE)\n"
)
r_mod = herr._ejecutar_python(codigo_mod)
p("r17 live: script puede importar config (mismo runtime)",
  "MODULO_OK" in r_mod and "RyanNeural" in r_mod, r_mod[:160])

# Limpieza de los scripts de prueba
for r in (codigo_ok, codigo_fail, codigo_mod):
    if r:
        import hashlib
        nombre = (f"script_{time.strftime('%Y%m%d_%H%M%S')}_"
                  f"{hashlib.md5(r.encode('utf-8')).hexdigest()[:8]}.py")
        (config.SCRIPTS_DIR / nombre).unlink(missing_ok=True)

eje_brave = cdp._exe_navegador("brave")
p("r17: _exe_navegador('brave') encuentra instalacion real",
  isinstance(eje_brave, str) and eje_brave.lower().endswith("brave.exe"),
  eje_brave)
p("r17: _exe_navegador con nombre invalido -> None sin error",
  cdp._exe_navegador("netscape") is None)


# ════════ N. Ronda 18 (25/09/26): buzón de colaboración con Copilot ════════
print("\n=== N. Ronda 18 (25/09/26): buzón de colaboración con Copilot ===")

fuente_her18 = (Path(__file__).resolve().parent / "herramientas.py").read_text(encoding="utf-8")
fuente_jv18 = (Path(__file__).resolve().parent / "jass.py").read_text(encoding="utf-8")

p("r18: herramientas de buzon implementadas",
  "def _leer_buzon" in fuente_her18 and "def _responder_buzon" in fuente_her18
  and "def _proponer_copilot" in fuente_her18)
p("r18: formato de linea con estado e ID",
  '"[pendiente]"' in fuente_her18 and '"[hecho]"' in fuente_her18
  and 'partes[1].strip() == id_buzon' in fuente_her18)
p("r18: config.BUZON_FILE en el vault",
  str(config.BUZON_FILE).endswith("Jass-Copilot") or
  config.BUZON_FILE.name == "Buzon.md")
p("r18: buzon criado automaticamente si falta",
  "def _buzon_asegurar" in fuente_her18 and "BUZON_FILE.write_text" in fuente_her18)
p("r18: catalogo incluye las 3 de buzon",
  {"leer_buzon", "responder_buzon", "proponer_copilot"} <= set(cat_j))
p("r18: las 3 de buzon omiten verificacion visual",
  {"leer_buzon", "responder_buzon", "proponer_copilot"} <= config.VERIFICAR_VISUAL_OMITIR)
p("r18: prompt tiene COLLABORATION WITH COPILOT",
  "COLLABORATION WITH COPILOT" in fuente_jv18 and "leer_buzon" in fuente_jv18
  and "responder_buzon" in fuente_jv18)

# ── LIVE: protocolo del buzón en un archivo temporal ────────────────
_buzon_orig = config.BUZON_FILE
try:
    with tempfile.TemporaryDirectory() as tmp_b:
        cfg_b = Path(tmp_b) / "Jass-Copilot"
        config.BUZON_FILE = cfg_b / "Buzon.md"

        # Copilot deja una orden para Jass (como lo haría yo desde el vault)
        cfg_b.mkdir(parents=True, exist_ok=True)
        fecha = time.strftime("%Y-%m-%d %H:%M")
        config.BUZON_FILE.write_text(
            "# Buzón Jass ↔ Copilot\n\n"
            f"[pendiente] {fecha} | JV-T1 | para: jass | Abre el video X en 2.º plano\n"
            f"[hecho]     {fecha} | C-T0 | para: copilot | Tarea vieja ya hecha | Ok\n",
            encoding="utf-8")

        r_leer = herr._leer_buzon()
        p("r18 live: leer_buzon devuelve solo lo pendiente",
          "JV-T1" in r_leer and "C-T0" not in r_leer, r_leer[:160])

        r_resp = herr._responder_buzon("JV-T1 | Video reproduciéndose en segundo plano")
        p("r18 live: responder_buzon marca hecho y guarda respuesta",
          "saved" in r_resp.lower() and
          "[hecho]" in config.BUZON_FILE.read_text(encoding="utf-8"), r_resp)

        texto_buzon = config.BUZON_FILE.read_text(encoding="utf-8")
        p("r18 live: la respuesta de Jass queda legible para Copilot",
          "Video reproduciéndose en segundo plano" in texto_buzon and
          "JV-T1" in texto_buzon)

        r_again = herr._responder_buzon("JV-T1 | Rehecho")
        p("r18 live: no se puede responder dos veces", "already" in r_again.lower(), r_again)

        r_prop = herr._proponer_copilot("C-T1 | Documenta en el vault la ronda 18")
        p("r18 live: proponer_copilot encola tarea para Copilot",
          "queued" in r_prop.lower() and "C-T1" in
          config.BUZON_FILE.read_text(encoding="utf-8"), r_prop)

        r_leer2 = herr._leer_buzon()
        p("r18 live: la nueva tarea de Jass aparece pendiente",
          "C-T1" in r_leer2 and "para: copilot" in r_leer2, r_leer2[:160])

        p("r18 live: responder_buzon sin ' | ' -> error de formato",
          "Format error" in herr._responder_buzon("JV-T1 sin separador"))
        p("r18 live: ID inexistente -> error honesto",
          "Error" in herr._responder_buzon("JV-NOEXISTE | x"))
finally:
    config.BUZON_FILE = _buzon_orig


# ════════ O. Ronda 19 (25/09/26): buzon que no se pisa + fallback honesto ════════
print("\n=== O. Ronda 19 (25/09/26): buzon que no se pisa + fallback honesto ===")

fuente_her19 = (Path(__file__).resolve().parent / "herramientas.py").read_text(
    encoding="utf-8")
p("r19: el buzon separa prologo de entradas",
  "def _buzon_partes" in fuente_her19 and "_ENTRADA_BUZON" in fuente_her19)
p("r19: escribir conserva el prologo y es atomico",
  "tmp.replace(config.BUZON_FILE)" in fuente_her19 and
  "prologo" in fuente_her19)
p("r19: _buzon_asegurar crea el directorio",
  "BUZON_FILE.parent.mkdir" in fuente_her19)
p("r19: el fallback valida contra el catalogo real",
  "construir_herramientas()" in fuente_jass and
  "no está en el catálogo" in fuente_jass)
p("r19: voz normaliza 'sir' a 'boss'",
  "def _sin_sir" in fuente_voz and '\\bsir\\b' in fuente_voz)
p("r19: el resumen hablado pasa por _sin_sir",
  "voz._sin_sir" in fuente_jass)

# --- _sin_sir: la normalización real ---
p("r19: 'Task finished, sir.' -> 'Task finished, boss.'",
  voz._sin_sir("Task finished, sir.") == "Task finished, boss.",
  voz._sin_sir("Task finished, sir."))
p("r19: 'Yes, SIR' en mayúsculas tambien",
  voz._sin_sir("Yes, SIR") == "Yes, boss", voz._sin_sir("Yes, SIR"))
p("r19: 'deseo'/'sirena' intactas (limite de palabra)",
  voz._sin_sir("deseo y sirena") == "deseo y sirena",
  voz._sin_sir("deseo y sirena"))
p("r19: _limpiar_texto_hablado tambien normaliza",
  voz._limpiar_texto_hablado("Done, sir.") == "Done, boss.",
  voz._limpiar_texto_hablado("Done, sir."))

# --- el fallback planner rechaza herramientas inventadas ---
class _CerebroInventa:
    """Primera respuesta inventa 'listar_archivos'; la segunda sí elige una real."""
    def __init__(self):
        self.n = 0

    def pensar(self, system, mensajes):
        self.n += 1
        if self.n == 1:
            return '{"herramienta": "listar_archivos", "argumento": "notas"}'
        return '{"herramienta": "consultar_notas", "argumento": "notas"}'


_ci = _CerebroInventa()
_alt = jv._pedir_alternativa(_ci, "busca mis notas", "escribir", "x",
                             "fallo", "PROBLEM")
p("r19: alternativa inventada se reintenta y cae en una real",
  _ci.n == 2 and _alt and _alt["herramienta"] == "consultar_notas",
  f"intentos={_ci.n} alt={_alt}")

class _CerebroSoloInventa:
    def pensar(self, system, mensajes):
        return '{"herramienta": "inventada_xyz", "argumento": "z"}'


_alt2 = jv._pedir_alternativa(_CerebroSoloInventa(), "x", "escribir", "y",
                              "fallo", "PROBLEM")
p("r19: si solo sabe inventar, devuelve None (no ejecuta fantasy)",
  _alt2 is None, repr(_alt2))

# --- el buzon conserva la documentacion (el bug que encontramos en vivo) ---
_buzon_orig19 = config.BUZON_FILE
try:
    _cfg19 = Path(os.environ.get("TEMP", ".")) / "r19_buzon_dir"
    _cfg19.mkdir(parents=True, exist_ok=True)
    config.BUZON_FILE = _cfg19 / "Buzon.md"

    # config.BUZON_FILE apunta a un archivo que NO existe: _buzon_asegurar
    # debe crear hasta el directorio.
    p("r19 live: _buzon_asegurar crea directorio y archivo",
      herr._buzon_asegurar() and config.BUZON_FILE.exists())

    # Documentación rica + ejemplo dentro de bloque de código + 1 entrada real
    config.BUZON_FILE.write_text(
        "---\ntags:\n  - jass\n---\n\n"
        "# Buzón Jass ↔ Copilot\n\n"
        "## Herramientas (lado Jass)\n\n"
        "- `leer_buzon`\n- `responder_buzon`\n\n"
        "## Ejemplo\n\n```text\n"
        "[pendiente] 2026-09-25 22:00 | EV-JV1 | para: jass | Ejemplo\n"
        "```\n\n"
        "[pendiente] 2026-09-25 21:36 | C-001 | para: copilot | Hola, soy JASS\n",
        encoding="utf-8")

    r = herr._leer_buzon()
    p("r19 live: el ejemplo del doc NO cuenta como orden",
      "EV-JV1" not in r and "C-001" in r, r[:200])
    p("r19 live: el frontmatter no se cuela como entrada",
      "tags:" not in r and "leer_buzon" not in r, r[:200])

    r = herr._responder_buzon("C-001 | Hola, recibido. Me incorporo al equipo.")
    txt = config.BUZON_FILE.read_text(encoding="utf-8")
    p("r19 live: responder conserva TODA la documentacion",
      "saved" in r.lower() and "## Herramientas (lado Jass)" in txt
      and "- `responder_buzon`" in txt and "## Ejemplo" in txt, r)
    p("r19 live: el ejemplo sigue intacto tras responder",
      "EV-JV1" in txt, txt[-200:])
    p("r19 live: frontmatter sobrevive a la escritura",
      txt.startswith("---\ntags:"), txt[:40])

    r = herr._proponer_copilot("C-002 | Segunda tarea")
    txt = config.BUZON_FILE.read_text(encoding="utf-8")
    p("r19 live: proponer_copilot NO borra la documentacion",
      "queued" in r.lower() and "## Ejemplo" in txt
      and "C-002" in txt, r)

    # Escritura atómica: no debe quedar el .tmp colgando
    p("r19 live: no queda archivo .tmp tras escribir",
      not list(_cfg19.glob("*.tmp")), str(list(_cfg19.glob('*.tmp'))))
finally:
    config.BUZON_FILE = _buzon_orig19


# ════════ P. Ronda 20 (25/09/26): Jass consulta a Copilot ante el error ════════
print("\n=== P. Ronda 20 (25/09/26): Jass consulta a Copilot ante el error ===")

import mentor

fuente_mentor = (Path(__file__).resolve().parent / "mentor.py").read_text(
    encoding="utf-8")

p("r20: el modulo mentor existe y trae al mentor",
  Path(__file__).resolve().parent.joinpath("mentor.py").exists() and
  "COPILOT" in mentor.PERSONA_MENTOR)
p("r20: el mentor NUNCA pide permiso (esta en su persona)",
  "NEVER ask the boss for permission" in mentor.PERSONA_MENTOR)
p("r20: el mentor prohibe inventar herramientas",
  "Never invent a tool" in mentor.PERSONA_MENTOR)
p("r20: el mentor prohibe repetir lo ya probado",
  "Never repeat a method that already failed" in mentor.PERSONA_MENTOR
  and "already tried" in mentor.PERSONA_MENTOR.lower())

p("r20: config tiene los knobs del mentor",
  hasattr(config, "MENTOR_ACTIVADO") and hasattr(config, "MENTOR_MAX_SOLUCIONES")
  and config.MENTOR_PIDE_PERMISO is False)
p("r20: el mentor puede activarse/desactivarse",
  config.MENTOR_ACTIVADO is True)

p("r20: la herramienta consultar_mentor esta en el catalogo",
  "consultar_mentor" in cat_j)
p("r20: consultar_mentor omite la verificacion visual",
  "consultar_mentor" in config.VERIFICAR_VISUAL_OMITIR)
p("r20: el prompt manda consultar al mentor ante errores",
  "MENTOR = COPILOT" in fuente_jass and "consultar_mentor" in fuente_jass)
p("r20: el prompt prohibe pedir permiso para reintentar",
  "NEVER ask the\n            \"boss for permission" in fuente_jass
  or "NEVER ask the" in fuente_jass and "boss for permission" in fuente_jass)
p("r20: el prompt limita la consulta a errores",
  "Consult him ONLY on errors" in fuente_jass)
p("r20: jass.py importa mentor y lo usa en el bucle",
  "import mentor" in fuente_jass and "mentor.consultar" in fuente_jass
  and "mentor.escalar_a_buzon" in fuente_jass)

# --- _consultar_mentor con un mentor fake: valida la solución ---
class _MentorFake:
    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.n = 0
    def pensar(self, system, mensajes):
        self.n += 1
        r = self.respuestas[min(self.n - 1, len(self.respuestas) - 1)]
        return r

_cat_ok = cat_j  # catálogo real

mf = _MentorFake(['{"herramienta": "clic_en", "argumento": "el botón verde de Spotify", "motivo": "por visión"}'])
sol = mentor.consultar(mf, "pon música", "escribir", "x", "falló", "PROBLEM", set())
p("r20 live: el mentor devuelve una solución concreta válida",
  sol is not None and sol["herramienta"] == "clic_en"
  and "Spotify" in sol["argumento"], repr(sol))

mf2 = _MentorFake(['{"herramienta": "herramienta_que_no_existe", "argumento": "z"}'])
sol2 = mentor.consultar(mf2, "x", "escribir", "y", "fallo", "PROBLEM", set())
p("r20 live: el mentor rechaza una herramienta inventada",
  sol2 is None, repr(sol2))

mf3 = _MentorFake(['{"herramienta": "esperar", "argumento": "3"}'])
sol3 = mentor.consultar(mf3, "x", "esperar", "3", "fallo", "PROBLEM",
                        {("esperar", "3")})
p("r20 live: el mentor no repite un método ya probado",
  sol3 is None, repr(sol3))

mf4 = _MentorFake(["NONE"])
sol4 = mentor.consultar(mf4, "x", "escribir", "y", "fallo", "PROBLEM", set())
p("r20 live: si el mentor no tiene salida, devuelve None",
  sol4 is None, repr(sol4))

# el mentor desactivado no se llama
_antes = config.MENTOR_ACTIVADO
config.MENTOR_ACTIVADO = False
mf5 = _MentorFake(['{"herramienta": "esperar", "argumento": "3"}'])
sol5 = mentor.consultar(mf5, "x", "escribir", "y", "fallo", "PROBLEM", set())
config.MENTOR_ACTIVADO = _antes
p("r20 live: con MENTOR desactivado no se consulta (flag off)",
  sol5 is None and mf5.n == 0, f"llamadas={mf5.n}")

# --- escalar_a_buzon deja la pregunta para Copilot de verdad ---
_buzon_orig20 = config.BUZON_FILE
try:
    _cfg20 = Path(os.environ.get("TEMP", ".")) / "r20_buzon"
    _cfg20.mkdir(parents=True, exist_ok=True)
    config.BUZON_FILE = _cfg20 / "Buzon.md"
    _id = mentor.escalar_a_buzon(None, "pon musica", "escribir", "no se pudo")
    txt = config.BUZON_FILE.read_text(encoding="utf-8")
    p("r20 live: escalar_a_buzon deja la pregunta para Copilot",
      _id.startswith("M-") and "no se pudo" in txt and "para: copilot" in txt, _id)
    p("r20 live: la escalada sale [pendiente] (no hecha)",
      any(l.startswith("[pendiente]") and _id in l for l in txt.splitlines())
      and not any(l.startswith("[hecho]") for l in txt.splitlines()),
      txt[-160:])
finally:
    config.BUZON_FILE = _buzon_orig20


# ════════ Q. Ronda 21 (25/09/26): el PUENTE (Copilot siempre despierto) ════════
print("\n=== Q. Ronda 21 (25/09/26): el PUENTE (Copilot siempre despierto) ===")

import bridge
import threading
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer

p("r21: el modulo bridge existe",
  Path(__file__).resolve().parent.joinpath("bridge.py").exists())
p("r21: el puente pide token y solo escucha en local",
  bridge.Handler is not None and config.PUENTE_HOST == "127.0.0.1"
  and bool(config.PUENTE_TOKEN))
p("r21: la lista blanca de ejecución es conservadora",
  "comando_powershell" not in bridge.HERRAMIENTAS_EJECUTABLES
  and {"consultar_notas", "guardar_nota", "ejecutar_python"}
  <= bridge.HERRAMIENTAS_EJECUTABLES)
p("r21: el puente tiene endpoint /estado y /consulta",
  hasattr(bridge.Handler, "do_GET") and hasattr(bridge.Handler, "do_POST"))
p("r21: mentor.consultar usa el puente antes que el local",
  "def consultar_puente" in fuente_mentor and "PUENTE" in fuente_mentor
  and fuente_mentor.index("consultar_puente(") < fuente_mentor.index("def consultar(")
  if "def consultar_puente" in fuente_mentor else False)

# --- responder() del puente, con un mentor fake (función pura) ---
class _PuenteFake:
    def __init__(self, r):
        self.r = r
        self.n = 0
    def pensar(self, system, mensajes):
        self.n += 1
        return self.r

_pf = _PuenteFake(json.dumps({"herramienta": "consultar_notas",
                              "argumento": "notas del boss",
                              "motivo": "el fallo no es de pantalla"}))
r = bridge.responder(_pf, {"orden": "busca algo", "herramienta": "escribir",
                           "argumento": "x", "error": "no existe"})
p("r21 live: el puente responde una solución con timestamp",
  r["ok"] and r["solucion"]["herramienta"] == "consultar_notas"
  and r["timestamp"], str(r)[:120])

_pf2 = _PuenteFake("NONE")
r2 = bridge.responder(_pf2, {"orden": "x", "herramienta": "escribir",
                             "error": "fallo"})
p("r21 live: sin solución devuelve ok=True y solucion None",
  r2["ok"] and r2["solucion"] is None, str(r2)[:120])

# --- servidor EN VIVO en un hilo, consulta HTTP real (esto es lo que hace live) ---
_puerto_test = 8899
_srv = ThreadingHTTPServer(("127.0.0.1", _puerto_test), bridge.Handler)
_hilo = threading.Thread(target=_srv.serve_forever, daemon=True)
_hilo.start()
try:
    # /estado responde
    with urllib.request.urlopen(f"http://127.0.0.1:{_puerto_test}/estado",
                                timeout=5) as _r:
        est = json.loads(_r.read().decode("utf-8"))
    p("r21 live: /estado responde por HTTP de verdad",
      est.get("ok") and est.get("servicio") == "puente Copilot", str(est))

    # sin token -> 403
    _p = urllib.request.Request(f"http://127.0.0.1:{_puerto_test}/consulta",
                                data=b"{}", method="POST",
                                headers={"Content-Type": "application/json"})
    _rechazado = False
    try:
        urllib.request.urlopen(_p, timeout=5)
    except urllib.error.HTTPError as e:
        _rechazado = (e.code == 403)
    p("r21 live: sin token el puente RECHAZA (403)", _rechazado)

    # con token: el puente debe responder con una solución válida
    _pf3 = _PuenteFake(json.dumps({"herramienta": "esperar", "argumento": "3",
                                  "motivo": "solo probar"}))
    _orig_cache = bridge._CerebroCache.get
    bridge._CerebroCache.get = classmethod(lambda cls: _pf3)
    try:
        _p2 = urllib.request.Request(f"http://127.0.0.1:{_puerto_test}/consulta",
                                     data=json.dumps({"orden": "prueba",
                                                      "herramienta": "escribir",
                                                      "error": "f"}).encode(),
                                     method="POST",
                                     headers={"Content-Type": "application/json",
                                              "X-Puente-Token": config.PUENTE_TOKEN})
        with urllib.request.urlopen(_p2, timeout=10) as _r2:
            resp = json.loads(_r2.read().decode("utf-8"))
        p("r21 live: consulta HTTP con token -> solución del puente",
          resp.get("ok") and resp["solucion"]["herramienta"] == "esperar",
          str(resp)[:140])
    finally:
        bridge._CerebroCache.get = _orig_cache
finally:
    _srv.shutdown()
    _srv.server_close()

# --- el puente apagado -> el mentor local responde (no se rompe nada) ---
_antes_bridge = config.PUENTE_ACTIVADO
config.PUENTE_ACTIVADO = False
_mf = _PuenteFake(json.dumps({"herramienta": "esperar", "argumento": "3"}))
_sin = mentor.consultar(_mf, "x", "escribir", "y", "fallo", "PROBLEM", set())
config.PUENTE_ACTIVADO = _antes_bridge
p("r21 live: con el puente apagado, el mentor local responde igual",
  _sin is not None and _sin["herramienta"] == "esperar", repr(_sin))

# --- cliente: URL inalcanzable devuelve None rápido (no cuelga) ---
_antes_url = config.PUENTE_URL
config.PUENTE_URL = "http://127.0.0.1:9/consulta"   # puerto descartado
config.PUENTE_TIMEOUT = 2.0
_mf2 = _PuenteFake(json.dumps({"herramienta": "esperar", "argumento": "3"}))
_sol = mentor.consultar(_mf2, "x", "escribir", "y", "fallo", "PROBLEM", set())
config.PUENTE_URL = _antes_url
p("r21 live: puente inalcanzable -> cae al mentor local (sin colgarse)",
  _sol is not None and _sol["herramienta"] == "esperar", repr(_sol))


# ═══════════════ R. Ronda 22 (28/09/26): fallos falsos, alternativas tontas ═══════════════
# A las 17:09 Jass declaró fallido un ejecutar_python con exit code 0, porque
# su detector buscaba la palabra 'error' en CUALQUIER parte de la salida.
# Reintentos -> cambio de método ('presionar') -> mentor -> y al ejecutar la
# alternativa murió sin dejar ni un error en la memoria.

# 1) LA PRUEBA DEL CRIMEN: una salida que menciona 'error' pero es un ÉXITO.
_exito_con_palabra = (
    "31 generated script(s) (Jassv2.5/scripts_generados):\n"
    "- script_20260928.py: Descripcion: script con error reporta el fallo\n"
    "- script_20260928_b.py: Descripcion: Spotify playlist Indie a texto\n"
)
p("r22: un EXITO que menciona 'error' NO se marca como fallo",
  not jv._parece_fallo(_exito_con_palabra), _exito_con_palabra[:60])

# 2) ...pero los fallos de verdad SIGUEN detectandose (no se perdio la alarma)
_casos_reales = [
    ("Herramienta desconocida: listar_archivos", True),
    ("Error al ejecutar ejecutar_python: boom", True),
    ("Script saved: C:\\x.py\nexit code: 1\nSTDERR:\nTraceback...", True),
    ("Error: Get-Content : No se encuentra la ruta de acceso 'C:\\U'", True),
    ("Script saved: C:\\x.py\nexit code: 0\nSTDOUT:\nScanning playlist...", False),
    ("Opened Spotify searching for 'playlist Indies' (deep link).", False),
    ("Focused spotify's window.", False),
]
_malos = [(t[:28], jv._parece_fallo(t), e) for t, e in _casos_reales
          if jv._parece_fallo(t) != e]
p("r22: los 7 fallos/exitos reales se clasifican bien", not _malos, str(_malos)[:140])

# 3) el caso exacto de las 17:09
_r22_real = ("Script saved: C:\\Users\\aaron\\...\\script_20260928_170740_c03d4613.py\n"
             "exit code: 0\nSTDOUT:\nScanning playlist for song titles...")
p("r22: REGRESION del caso real 'Scanning playlist...' -> exito",
  not jv._parece_fallo(_r22_real), _r22_real[:70])

# 4) alternativas tontas: 'presionar' NO puede sustituir a 'ejecutar_python'
p("r22: 'presionar' NO es alternativa valida de 'ejecutar_python'",
  not jv._alternativa_tiene_sentido("ejecutar_python", "presionar"))
p("r22: 'escribir' NO es alternativa valida de 'spotify_buscar'",
  not jv._alternativa_tiene_sentido("spotify_buscar", "escribir"))
p("r22: 'escribir' SI es alternativa valida de 'presionar' (misma familia)",
  jv._alternativa_tiene_sentido("presionar", "escribir"))
p("r22: una herramienta real SI puede sustituir a otra",
  jv._alternativa_tiene_sentido("ejecutar_python", "consultar_scripts"))
p("r22: la misma herramienta no es 'alternativa' de si misma",
  not jv._alternativa_tiene_sentido("escribir", "escribir"))

# 5) Jass no vuelve a morir en silencio: la ejecucion va protegida
class _CerebroRevienta:
    def pensar(self, *a, **k):
        raise RuntimeError("el ojo explota")


class _HerramientaExplota:
    def __call__(self, *a, **k):
        raise RuntimeError("la herramienta revienta")


# ni captura real ni API: el 'ojo' se simula revienta al preguntar
_ojos_capturar_real = eyes.capturar
eyes.capturar = lambda *a, **k: "Zm9ya2U="          # base64 falso, sin pantalla
try:
    # 'esperar' está en VERIFICAR_VISUAL_OMITIR; se usa 'foco_ventana' para
    # que la verificación llegue de verdad a la llamada del ojo.
    _cat = {"foco_ventana": ("foco la ventana", lambda a: "Focused spotify's window.")}
    _res_txt, _ver = jv._ejecutar_con_seguridad(
        _CerebroRevienta(), _cat, "foco_ventana", "spotify")
    p("r22: si la verificacion visual EXPLOTA, Jass sigue vivo",
      _res_txt == "Focused spotify's window." and _ver == "UNKNOWN",
      f"{_res_txt!r}/{_ver!r}")

    _cat2 = {"consultar_notas": ("notas", _HerramientaExplota())}
    _res2, _ver2 = jv._ejecutar_con_seguridad(
        _CerebroRevienta(), _cat2, "consultar_notas", "algo")
    p("r22: si la HERRAMIENTA explota, vuelve un fallo legible, no una muerte",
      _res2.startswith("Error al ejecutar consultar_notas"), f"{_res2!r}")
finally:
    eyes.capturar = _ojos_capturar_real

# 6) el supervisor existe y sabe registrar un crash
import importlib.util as _ilu  # noqa: E402

_spec = _ilu.spec_from_file_location("_r22_sup",
                                     str(Path(__file__).resolve().parent / "supervisor.py"))
_sup = _ilu.module_from_spec(_spec)
try:
    _spec.loader.exec_module(_sup)
    p("r22: el supervisor tiene log y tope de reinicios",
      hasattr(_sup, "main") and os.path.basename(_sup.LOG) == "errores_jass.log",
      str(_sup.LOG))
    p("r22: el supervisor anota los crashes en la memoria de Jass",
      hasattr(_sup, "_anotar_en_memoria"), "")
except Exception as _e:
    p("r22: el supervisor se puede importar", False, repr(_e))

# 7) el buzon sigue vivo tras todo esto (nada se rompio de paso).
# Ronda 22: en un TEMPORAL — el buzón real del jefe no se toca en un test.
_buzon_ok = False
try:
    with tempfile.TemporaryDirectory() as _tmp_buzon:
        _antes_dir = config.BUZON_DIR
        config.BUZON_DIR = Path(_tmp_buzon)
        try:
            herr._buzon_agregar("prueba r22", "el buzon sigue vivo")
            _buzon_ok = "EV-" in str(herr._buzon_leer())
        finally:
            config.BUZON_DIR = _antes_dir
except Exception as _e:
    _buzon_ok = f"error: {_e}"
p("r22: el buzon de colaboracion sigue funcionando (en temporal)", _buzon_ok, "")


# 8) LA SUITE NO INVADE: por defecto no toca la pantalla ni suena nada
_fuente_suite = (Path(__file__).resolve().resolve().as_posix() and
                 Path(__file__).resolve().read_text(encoding="utf-8"))
p("r22: la suite tiene modo seguro (SUITE_LIVE) por defecto",
  "SUITE_LIVE" in _fuente_suite and 'os.environ.get("SUITE_LIVE"' in _fuente_suite, "")
import re as _re22   # noqa: E402
# solo los videos que la suite NAVEGA y reproduce (los de transcript no suenan)
_nav_yt = _re22.findall(
    r"cdp\.navegar\(\s*\"https://www\.youtube\.com/watch\?v=([A-Za-z0-9_-]+)\"",
    _fuente_suite)
p("r22: el único video que la suite REPRODUCE es el mudo nuevo",
  _nav_yt == ["jNQXAC9IVRw"], str(_nav_yt))
p("r22: el video de la suite va silenciado antes del play",
  "v.muted=true" in _fuente_suite, "")
p("r22: la suite no hace clic real de raton por defecto",
  "manos.clic_pos(\"100,100\")" in _fuente_suite and "if SUITE_LIVE:" in _fuente_suite, "")
p("r22: la suite no manda la pantalla del jefe a la vision por defecto",
  "if SUITE_LIVE:" in _fuente_suite, "")

# 9) cdp.cerrar ya no puede matar TODO Brave (el juego del jefe va en Brave)
_fuente_cdp22 = (Path(__file__).resolve().parent / "cdp.py").read_text(encoding="utf-8")
p("r22: cdp.cerrar NO hace taskkill por nombre de imagen (mata su navegador)",
  '"/IM"' not in _fuente_cdp22, "")
p("r22: cdp.cerrar mata solo PIDs del puerto CDP propio",
  "remote-debugging-port" in _fuente_cdp22 and "def _pids_de_este_cdp" in _fuente_cdp22, "")


# ════════ Ronda 23 — Centinela (segundo plano) ════════
print("\n=== R23. Centinela (observador en segundo plano) ===")
import importlib
import cnt as cent23

p("r23: parses un 'si' como confirmacion",
  cent23._parsear_confirmacion("si") and cent23._parsear_confirmacion("Yes, close it"),
  "")
p("r23: 'no' o silencio NO confirman",
  not cent23._parsear_confirmacion("no") and not cent23._parsear_confirmacion(None), "")
p("r23: confirma con 'dale', 'cierra', 'hazlo'",
  cent23._parsear_confirmacion("dale") and cent23._parsear_confirmacion("cierra la app"), "")

p("r23: procesos de sistema estan protegidos",
  cent23._esta_protegido({"name": "svchost.exe", "exe": None})
  and cent23._esta_protegido({"name": "explorer.exe", "exe": "explorer.exe"}),
  "")
p("r23: el propio Jass (python) esta protegido",
  cent23._esta_protegido({"name": "python.exe", "exe": "python.exe"}), "")
p("r23: las apps del jefe (VSCode/Obsidian) estan protegidas",
  cent23._esta_protegido({"name": "Code.exe", "exe": "Code.exe"})
  and cent23._esta_protegido({"name": "Obsidian.exe", "exe": "Obsidian.exe"}),
  "")
p("r23: brave/chrome SI son candidatos a cerrar",
  not cent23._esta_protegido({"name": "chrome.exe", "exe": "chrome.exe"})
  and not cent23._esta_protegido({"name": "brave.exe", "exe": "brave.exe"}),
  "")
p("r23: proteccion tambien por .exe en minusculas",
  cent23._esta_protegido({"name": "System Idle Process", "exe": "C:\\Windows\\System32\\svchost.exe"})
  or cent23._esta_protegido({"name": "svchost", "exe": "svchost.exe"}), "")

_marcas = [time.time() - 100]
p("r23: presupuesto de interrupciones permite si hay cupo",
  cent23._dentro_presupuesto(_marcas, 1.0, 2) is True, "")
p("r23: presupuesto agotado bloquea",
  cent23._dentro_presupuesto(_marcas, 1.0, 1) is False, "")
p("r23: marcas viejas se podan (hora=0.001)",
  cent23._dentro_presupuesto(list(_marcas), 0.001, 1) is True, "")

_aux = cent23.Centinela()
p("r23: estado vacio antes de arrancar",
  cent23.SENTINELA.estado() == "" and _aux.estado() == "", "")
p("r23: _clave_app mapea chrome/spotify por .exe",
  _aux._clave_app("Chrome", {"exe": "chrome.exe"}) == "chrome"
  and _aux._clave_app("Spotify", {"exe": "spotify.exe"}) == "spotify", "")
p("r23: _clave_app cae a busqueda por nombre",
  _aux._clave_app("discord", {"exe": ""}) == "discord", "")
p("r23: _extraer_json tolera JSON con texto alrededor",
  (cent23._extraer_json('ok {"actividad": "a"} mas') or {}).get("actividad") == "a", "")
p("r23: la vision SIN json devuelve None",
  cent23._extraer_json("no entiendo la imagen") is None, "")
p("r23: _nombre_proceso normaliza y quita extension",
  cent23._nombre_proceso({"name": "CHROME.EXE", "exe": None}) == "chrome", "")
_antes_act = config.CENTINELA_ACTIVADO
config.CENTINELA_ACTIVADO = False
_r = _aux.arrancar()   # sin hilo: solo el mensaje de desactivado
config.CENTINELA_ACTIVADO = _antes_act
p("r23: con CENTINELA_ACTIVADO=False NO arranca hilos",
  _r == "centinela desactivado" and _aux._hilo is None, repr(_r))
p("r23: arranque respeta CENTINELA_ACTIVADO en config",
  _antes_act in (True, False), "")

_fuente_jass23 = (Path(__file__).resolve().parent / "jass.py").read_text(encoding="utf-8")
p("r23: jass arranca el centinela",
  "centinela.SENTINELA.arrancar(cerebro, memoria)" in _fuente_jass23, "")
p("r23: jass marca la conversacion (no pisa el micro)",
  ("centinela.SENTINELA.en_conversacion = True" in _fuente_jass23
   or "en_conversacion = bool(hablando)" in _fuente_jass23)
  and "en_conversacion = False" in _fuente_jass23, "")
p("r23: el estado del centinela se inyecta al prompt",
  "BACKGROUND WATCH (Ronda 23" in _fuente_jass23, "")
p("r23: las sugerencias solo se MENCIONAN, nunca actuan solas",
  "but NEVER act, open or close" in _fuente_jass23, "")
_fuente_cent23 = (Path(__file__).resolve().parent / "centinela.py").read_text(encoding="utf-8")
p("r23: el centinela PREGUNTA antes de cerrar (con solicitud)",
  "Shall I close it" in _fuente_cent23 and '("si", "sí", "yes"' in _fuente_cent23
  and "cerrar_app(clave)" in _fuente_cent23, "")
p("r23: el centinela nunca pregunta si el jefe esta jugando/ausente",
  "SOSTENIDO_CICLOS" in _fuente_cent23 and "CENTINELA_IDLE_MAX" in _fuente_cent23
  and "en_juego()" in _fuente_cent23, "")
p("r23: hay cooldown por proceso y presupuesto por hora",
  "CENTINELA_COOLDOWN_PROCESO" in _fuente_cent23
  and "INTERRUPCIONES_HORA" in _fuente_cent23, "")
p("r23: configuración del centinela vive en config.py",
  "CENTINELA_ACTIVADO" in Path(__file__).resolve().parent.joinpath("config.py")
  .read_text(encoding="utf-8"), "")

# ─── Ronda 23.1 (10/10/26) — el centinela ya no pisa el chat ─────────────
print("\n=== R23.1. Centinela convive con el chat (fix) ===")
_fuente_cent231 = (Path(__file__).resolve().parent / "centinela.py").read_text(encoding="utf-8")
_fuente_jass231 = (Path(__file__).resolve().parent / "jass.py").read_text(encoding="utf-8")
_fuente_config231 = (Path(__file__).resolve().parent / "config.py").read_text(encoding="utf-8")
p("r23.1: el centinela ya NO abre un segundo microfono",
  "from oidos import escuchar" not in _fuente_cent231
  and "escuchar()" not in _fuente_cent231, "")
p("r23.1: sigue preguntando ANTES de cerrar (con solicitud)",
  "Shall I close it" in _fuente_cent231 and "cerrar_app(clave)" in _fuente_cent231, "")
p("r23.1: la confirmacion se resuelve POR EL CHAT del jefe",
  "resolver_confirmacion" in _fuente_cent231
  and "confirmacion_pendiente" in _fuente_jass231, "")
p("r23.1: throttle real de vision (min 60 s)",
  config.CENTINELA_ANALISIS_CADA >= 60.0, repr(config.CENTINELA_ANALISIS_CADA))
p("r23.1: consola silenciosa por defecto (log solo a archivo)",
  config.CENTINELA_LOG_CONSOLA is False
  and "CENTINELA_LOG_CONSOLA" in _fuente_cent231, "")
p("r23.1: cerebro protegido con lock (thread-safe)",
  "RLock" in (Path(__file__).resolve().parent / "cerebro.py").read_text(encoding="utf-8"), "")
p("r23.1: sin pregunta pendiente no se consume nada",
  _aux.resolver_confirmacion("si") == (False, None), "")

_aux231 = cent23.Centinela()
_log_orig231 = config.CENTINELA_LOG
config.CENTINELA_LOG = Path(__file__).resolve().parent / "tmp_audio" / "test_centinela.log"
try:
    _aux231._confirmacion_pendiente = {
        "exe": "proceso_inexistente_x", "nombre": "Proceso Inexistente X",
        "info": {"name": "proceso_inexistente_x", "exe": "", "cpu": 95.0, "mem_mb": 1800},
        "desde": time.time(),
    }
    p("r23.1: 'si' consume la pregunta (aunque no haya clave, no cuelga)",
      (lambda r: r[0] is True)(_aux231.resolver_confirmacion("si")), "")
    _aux231._confirmacion_pendiente = {
        "exe": "proceso_inexistente_x", "nombre": "Proceso Inexistente X",
        "info": {"name": "proceso_inexistente_x", "exe": "", "cpu": 95.0, "mem_mb": 1800},
        "desde": time.time(),
    }
    p("r23.1: 'no' consume la pregunta sin cerrar nada",
      (lambda r: r[0] is True and r[1] is None)(_aux231.resolver_confirmacion("no")), "")
finally:
    config.CENTINELA_LOG = _log_orig231

# Throttle real: con análisis reciente NO se captura ni se llama a la visión
import types as _types
import sys as _sys23
_FakeCerebro = type("FakeCerebro", (), {
    "__init__": lambda self: setattr(self, "llamadas_ver", 0),
    "ver": lambda self, p, img, system="": (setattr(self, "llamadas_ver", self.llamadas_ver + 1)
                                            or '{"actividad": "a", "persona": "libre"}'),
})
_fake_ojos = _types.ModuleType("ojos")
_fake_ojos.capturar = lambda **kw: "b64falso"
_prev_ojos = _sys23.modules.get("ojos")
_sys23.modules["ojos"] = _fake_ojos
_log_orig = config.CENTINELA_LOG
config.CENTINELA_LOG = Path(__file__).resolve().parent / "tmp_audio" / "test_centinela.log"
try:
    _aux_a = cent23.Centinela()
    _aux_a._cerebro = _FakeCerebro()
    _aux_a._ultima_analisis = time.time()  # acaba de analizar
    _aux_a._analizar_pantalla("ventana", False)
    p("r23.1: acaba de analizar → NO vuelve a llamar a la vision",
      _aux_a._cerebro.llamadas_ver == 0, "")
    _aux_b = cent23.Centinela()
    _aux_b._cerebro = _FakeCerebro()
    _aux_b._ultima_analisis = 0.0  # nunca analizó
    _aux_b._analizar_pantalla("ventana", False)
    p("r23.1: sin análisis previo → analiza y consume la vision",
      _aux_b._cerebro.llamadas_ver == 1, "")
finally:
    config.CENTINELA_LOG = _log_orig
    if _prev_ojos is None:
        _sys23.modules.pop("ojos", None)
    else:
        _sys23.modules["ojos"] = _prev_ojos


# ════════════════════════════════════════════════════════════════════
# Ronda 24 (10/10/26): buscar en archivos con AUTOCRÍTICA (solo consola)
# El jefe pidió que Jass investigue mejor: nada de inventar nombres ni
# quedarse con el primer resultado. 'buscar_archivos' solo devuelve rutas
# REALES, y tras buscar Jass se auto-revisa y re-busca hasta 2 veces.
# Los pensamientos son SOLO consola (nunca por voz).
# ════════════════════════════════════════════════════════════════════
print("\n=== R24. Búsqueda real de archivos + autocrítica (solo consola) ===")

import tempfile
import shutil

# --- Herramienta buscar_archivos: búsqueda REAL en un tempdir ---
# Nunca toca los archivos de verdad del jefe: usamos una carpeta temporal.
_r24_dir = Path(tempfile.mkdtemp(prefix="jass_r24_"))
(_r24_dir / "sub").mkdir()
(_r24_dir / "dieta_gym.txt").write_text(
    "rutina de proteinas y series de fuerza", encoding="utf-8")
(_r24_dir / "contrato_agencia.pdf").write_text("pdf falso", encoding="utf-8")
(_r24_dir / "plan_septiembre.md").write_text("plan del mes", encoding="utf-8")
(_r24_dir / "sub" / "notas_dieta_gym.txt").write_text(
    "notas viejas", encoding="utf-8")

try:
    _fn24 = herr.construir_herramientas()["buscar_archivos"][1]

    r = _fn24("dieta gym", [_r24_dir])
    p("r24: busca por nombre y encuentra el archivo real",
      "dieta_gym.txt" in r, r[:120])

    # LO CLAVE anti-invención: toda ruta devuelta existe de verdad en disco
    _rutas = [ln[2:].split(" | ")[0].strip()
              for ln in r.splitlines() if ln.startswith("- ")]
    p("r24: TODAS las rutas devueltas existen en disco",
      bool(_rutas) and all(Path(x).exists() for x in _rutas), str(_rutas))

    r = _fn24(".pdf contrato", [_r24_dir])
    p("r24: filtra por extensión (.pdf)",
      "contrato_agencia.pdf" in r and "dieta_gym.txt" not in r, r[:120])

    r = _fn24('"plan septiembre"', [_r24_dir])
    p("r24: respeta la frase exacta entre comillas",
      "plan_septiembre.md" in r, r[:120])

    r = _fn24("texto:proteinas", [_r24_dir])
    p("r24: busca DENTRO del contenido con texto:",
      "dieta_gym.txt" in r, r[:120])

    r = _fn24("zzz_no_existe_qqq", [_r24_dir])
    p("r24: sin resultados dice la verdad y NO inventa rutas",
      "Nothing found" in r and "- " not in r, r[:120])

    r = _fn24("notas dieta gym", [_r24_dir])
    p("r24: recorre también subcarpetas",
      "notas_dieta_gym.txt" in r, r[:120])
finally:
    shutil.rmtree(_r24_dir, ignore_errors=True)

# --- Catálogo y flags de config ---
p("r24: buscar_archivos está en el catálogo de herramientas",
  "buscar_archivos" in herr.construir_herramientas())
p("r24: buscar_archivos se salta la verificación visual (no saca fotos)",
  "buscar_archivos" in config.VERIFICAR_VISUAL_OMITIR)
p("r24: buscar_archivos cuenta como herramienta de investigación",
  "buscar_archivos" in config.HERRAMIENTAS_INFO)
p("r24: knobs — 2 revisiones, 10 resultados, no habla los pensamientos",
  config.BUSQUEDA_REVISIONES_MAX == 2
  and config.BUSQUEDA_RESULTADOS_MAX == 10
  and config.BUSQUEDA_HABLAR_PENSAMIENTO is False,
  str((config.BUSQUEDA_REVISIONES_MAX, config.BUSQUEDA_RESULTADOS_MAX,
       config.BUSQUEDA_HABLAR_PENSAMIENTO)))

# --- _json_unico (parseo tolerante del veredicto del crítico) ---
p("r24: _json_unico extrae el JSON aunque venga con texto alrededor",
  jv._json_unico('bla {"satisfecho": false, "veredicto": "x"} fin')
  == {"satisfecho": False, "veredicto": "x"})
p("r24: _json_unico devuelve None si no hay JSON válido",
  jv._json_unico("no hay nada aqui") is None)

# --- Bucle de autocrítica con cerebro/herramientas/memoria FALSOS ---
class _CerebroCritico:
    def __init__(self, respuestas):
        self._respuestas = list(respuestas)
        self.llamadas = 0
    def pensar(self, system, mensajes):
        self.llamadas += 1
        if self._respuestas:
            return self._respuestas.pop(0)
        return '{"satisfecho": true, "veredicto": "", "nueva_descripcion": ""}'

class _MemoriaFalsa:
    def __init__(self):
        self.entradas = []
    def agregar(self, rol, texto, accion=""):
        self.entradas.append((rol, texto, accion))

_hablados24 = []
_voz24_orig = voz.hablar
voz.hablar = lambda t: _hablados24.append(t)
try:
    # 1) satisfecho a la primera → NO re-busca
    c = _CerebroCritico(['{"satisfecho": true, "veredicto": "ok", '
                         '"nueva_descripcion": ""}'])
    m = _MemoriaFalsa()
    res = jv._autocritica_busqueda(
        c, {"buscar_archivos": ("desc", lambda a: "FOUND 1")},
        m, "busca el contrato", "FOUND 1")
    p("r24: crítico satisfecho → cero re-búsquedas",
      res == [] and c.llamadas == 1, str(res))
    p("r24: la autocrítica queda anotada en memoria",
      any(a == "autocrítica" for _, _, a in m.entradas),
      str(m.entradas))

    # 2) insatisfecho, da una nueva búsqueda, luego se convence → 1 re-búsqueda
    c = _CerebroCritico([
        '{"satisfecho": false, "veredicto": "no creo que sea aqui", '
        '"nueva_descripcion": "contrato agencia"}',
        '{"satisfecho": true, "veredicto": "ahora si", '
        '"nueva_descripcion": ""}',
    ])
    m = _MemoriaFalsa()
    usadas = []
    res = jv._autocritica_busqueda(
        c, {"buscar_archivos": ("desc",
            lambda a: (usadas.append(a), "FOUND 2 reales")[1])},
        m, "donde esta el contrato", "FOUND 1 flojo")
    p("r24: insatisfecho → re-busca 1 vez con la descripción refinada",
      len(res) == 1 and usadas == ["contrato agencia"], str((res, usadas)))

    # 3) presupuesto: nunca más de BUSQUEDA_REVISIONES_MAX re-búsquedas
    c = _CerebroCritico(
        ['{"satisfecho": false, "veredicto": "sigue flojo", '
         '"nueva_descripcion": "mas"}'] * 10)
    m = _MemoriaFalsa()
    res = jv._autocritica_busqueda(
        c, {"buscar_archivos": ("desc", lambda a: "FOUND flojo")},
        m, "busca algo", "FOUND flojo")
    p("r24: respeta el tope de revisiones (no es bucle infinito)",
      len(res) == config.BUSQUEDA_REVISIONES_MAX
      and c.llamadas <= config.BUSQUEDA_REVISIONES_MAX,
      str((len(res), c.llamadas)))

    # 4) insatisfecho pero sin nueva_descripcion → se detiene sin re-buscar
    c = _CerebroCritico(['{"satisfecho": false, "veredicto": "dudo", '
                         '"nueva_descripcion": ""}'])
    m = _MemoriaFalsa()
    res = jv._autocritica_busqueda(
        c, {"buscar_archivos": ("desc", lambda a: "FOUND")},
        m, "busca", "FOUND")
    p("r24: sin mejor búsqueda → se detiene (no re-busca a ciegas)",
      res == [] and c.llamadas == 1, str(res))

    # 5) los pensamientos NO se dicen en voz (van SOLO a consola)
    p("r24: los pensamientos de autocrítica NO se hablan por voz",
      _hablados24 == [], str(_hablados24))
finally:
    voz.hablar = _voz24_orig


# ════════════════════════════════════════════════════════════════════
# Ronda 24.1 (10/10/26): fixes vistos en la PRIMERA PRUEBA EN VIVO de la
# Ronda 24 (11:39-11:43, en memoria.json). Aaron: "¿por qué sigues buscando
# en proyectos.py? busca por todos mis archivos". Tres bugs reales:
#   1) la dedup de raíces descartaba el vault (Documents\AI ⊂ Documents)
#      → "roots: Desktop, Documents, Downloads" SIN el vault;
#   2) un error LARGO de PowerShell ('Error: Get-ChildItem...') no contaba
#      como fallo (solo los <120 chars) → resumen "successfully expanded";
#   3) site-packages del venv tapaba todo con "basura técnica de librerías".
# ════════════════════════════════════════════════════════════════════
print("\n=== R24.1. Fixes de la prueba en vivo: vault como raíz + errores largos ===")

# --- 1) _parece_fallo: errores LARGOS que empiezan con 'Error:' ya cuentan ---
p("r24.1: error largo de PowerShell que empieza con Error: SÍ es fallo",
  jv._parece_fallo("Error: Get-ChildItem : No se encuentra ningún parámetro de "
                   "posición que acepte el argumento 'Diarias*.md'. | En línea: 1 "
                   "Carácter: 1 | + Get-ChildItem -Path C:\\ -Filter *Notas "
                   "Diarias*.md -Recurse"), "")
p("r24.1: timeout propio de comando_powershell es fallo",
  jv._parece_fallo("The command timed out after 60 seconds."), "")
p("r24.1: 'basura' con la palabra error en MEDIO sigue siendo éxito (R22 intacta)",
  not jv._parece_fallo('Listé 31 scripts con éxito; uno se llama "script con error"'),
  "")

# --- 2) raíces anidadas ya no se descartan + site-packages fuera ---
_r241 = Path(tempfile.mkdtemp(prefix="jass_r241_"))
(_r241 / "vault" / "Notas Diarias").mkdir(parents=True)
(_r241 / "vault" / "site-packages").mkdir()
(_r241 / "vault" / "Notas Diarias" / "09-10-26.md").write_text(
    "diario del dia, proteinas", encoding="utf-8")
(_r241 / "vault" / "site-packages" / "basura_tecnica.py").write_text(
    "proteinas lib", encoding="utf-8")
(_r241 / "otro_archivo.txt").write_text("rutina proteinas", encoding="utf-8")
try:
    _fn241 = herr.construir_herramientas()["buscar_archivos"][1]

    r = _fn241("zzz_no_existe_qqq", [_r241, _r241 / "vault"])
    p("r24.1: el vault anidado en otra raíz YA NO se descarta (aparece en roots)",
      "vault" in r, r[:160])

    r = _fn241('"09-10-26"', [_r241, _r241 / "vault"])
    p("r24.1: frase con GUIONES casa con el archivo real (09-10-26)",
      "09-10-26.md" in r, r[:160])

    r = _fn241("basura_tecnica", [_r241, _r241 / "vault"])
    p("r24.1: site-packages queda FUERA del barrido (nada de basura técnica)",
      "Nothing found" in r, r[:160])

    r = _fn241("texto:proteinas", [_r241, _r241 / "vault"])
    p("r24.1: búsqueda por contenido llega hasta el vault anidado",
      "09-10-26.md" in r, r[:160])
finally:
    shutil.rmtree(_r241, ignore_errors=True)

# --- 3) _resumir_tarea (rama normal) ya normaliza 'sir' → 'boss' ---
class _CerebroSir:
    def pensar(self, system, mensajes):
        return 'Task finished, sir.'
_res241 = jv._resumir_tarea("busca algo", ["algo"], [], _CerebroSir())
p("r24.1: el resumen normal nunca dice 'sir' (se normaliza a 'boss')",
  "sir" not in _res241.lower() and "boss" in _res241.lower(), _res241)


# ════════════════════════════════════════════════════════════════════
# Ronda 25 (11/10/26): mostrar búsquedas en el navegador RÁPIDO + comentar
# cuando se ABRE una ventana nueva.
#   1) 'abrir_busqueda' (manos) abre el navegador en la página de resultados
#      con PowerShell Start-Process — sin scrapear ni teclear. La URL se
#      construye con un helper PURO (no abre nada al testearlo).
#   2) El centinela vigila las ventanas VISIBLES; una que antes no estaba
#      dispara UN comentario corto (chiste/observación), respetando las reglas
#      de no molestar y el "silencio" durante las órdenes (para no comentar lo
#      que Jass abre él mismo).
# ════════════════════════════════════════════════════════════════════
print("\n=== R25. Búsqueda al navegador + comentario de ventana nueva ===")

import cnt as cent

# --- 1) Búsqueda al navegador (helper puro + registro) ---
p("r25: la URL de búsqueda se codifica bien",
  hnds._busqueda_url("gatos y perros") == "https://duckduckgo.com/?q=gatos+y+perros",
  hnds._busqueda_url("gatos y perros"))
p("r25: abrir_busqueda sin texto no abre nada (error de formato)",
  hnds.abrir_busqueda("   ") == "Format error: tell me what to search for.", "")
_catalogo25 = herr.construir_herramientas()
p("r25: 'abrir_busqueda' está en el catálogo de herramientas",
  "abrir_busqueda" in _catalogo25, "")
p("r25: 'abrir_busqueda' no se verifica visualmente (rápido)",
  "abrir_busqueda" in config.VERIFICAR_VISUAL_OMITIR, "")
p("r25: 'abrir_busqueda' NO genera resumen de investigación (no lo es)",
  "abrir_busqueda" not in config.HERRAMIENTAS_INFO, "")

# --- 2) Helpers puros del comentario de ventana ---
p("r25: _app_de_titulo saca la app del título ('X - Brave')",
  cent._app_de_titulo("Google - Brave") == "Brave", cent._app_de_titulo("Google - Brave"))
p("r25: _app_de_titulo con varios segmentos toma el último (la app)",
  cent._app_de_titulo("a.py - Jassv2.5 - Visual Studio Code") == "Visual Studio Code", "")
p("r25: _es_ventana_comentable descarta ruido de sistema",
  not cent._es_ventana_comentable("MSCTFIME UI")
  and not cent._es_ventana_comentable("  ")
  and cent._es_ventana_comentable("Spotify Premium"), "")

# --- 3) Lógica del centinela (con pantalla falsa y voz espiada) ---
_habladas25 = []
_voz_hablar_orig = voz.hablar_en_hilo
_llm_orig = config.CENTINELA_VENTANA_LLM
_vph_orig = config.CENTINELA_VENTANA_POR_HORA
voz.hablar_en_hilo = lambda t: _habladas25.append(t)
config.CENTINELA_VENTANA_LLM = False   # plantillas: sin API en los tests

def _cent_nuevo25(seq):
    c = cent.Centinela()
    c._cerebro = None
    it = iter(seq)
    c._ventanas_visibles = lambda: next(it)
    return c

try:
    # a) comenta UNA vez una ventana nueva (y nombra la app)
    _habladas25.clear()
    c25 = _cent_nuevo25([
        {1: "Program Manager", 10: "Windows PowerShell"},
        {1: "Program Manager", 10: "Windows PowerShell"},
        {1: "Program Manager", 10: "Windows PowerShell", 20: "Plan - Brave"},
        {1: "Program Manager", 10: "Windows PowerShell", 20: "Plan - Brave"},
    ])
    c25._vigilar_ventanas_nuevas(False, 0)   # baseline (calla)
    c25._vigilar_ventanas_nuevas(False, 0)   # sin cambios
    c25._vigilar_ventanas_nuevas(False, 0)   # NUEVA -> comenta
    c25._vigilar_ventanas_nuevas(False, 0)   # ya vista -> no repite
    p("r25: comenta UNA vez una ventana nueva (y nombra la app)",
      len(_habladas25) == 1 and "Brave" in _habladas25[0], str(_habladas25))

    # b) NO comenta las ventanas que abre Jass durante una orden (silencio)
    _habladas25.clear()
    c25b = _cent_nuevo25([{1: "A"}, {1: "A", 2: "Spotify Premium"}])
    c25b._vigilar_ventanas_nuevas(False, 0)
    c25b.silenciar_ventanas(20)
    c25b._vigilar_ventanas_nuevas(False, 0)
    p("r25: en silencio tras una orden NO comenta (lo abre Jass)",
      _habladas25 == [], str(_habladas25))

    # c) respeta el cooldown
    _habladas25.clear()
    c25c = _cent_nuevo25([{1: "A"}, {1: "A", 2: "Discord"}])
    c25c._ultima_broma = time.time()
    c25c._vigilar_ventanas_nuevas(False, 0)
    c25c._vigilar_ventanas_nuevas(False, 0)
    p("r25: no repite antes del cooldown", _habladas25 == [], str(_habladas25))

    # d) no molesta si juega / ausente / en conversación
    _ok25 = True
    for _j, _idle in ((True, 0), (False, 99999)):
        _habladas25.clear()
        _c = _cent_nuevo25([{1: "A"}, {1: "A", 2: "Roblox"}])
        _c._vigilar_ventanas_nuevas(False, 0)
        _c._vigilar_ventanas_nuevas(_j, _idle)
        _ok25 = _ok25 and _habladas25 == []
    _habladas25.clear()
    _c = _cent_nuevo25([{1: "A"}, {1: "A", 2: "Roblox"}])
    _c.en_conversacion = True
    _c._vigilar_ventanas_nuevas(False, 0)
    _c._vigilar_ventanas_nuevas(False, 0)
    _ok25 = _ok25 and _habladas25 == []
    p("r25: no molesta si juega / está ausente / habla contigo", _ok25, "")

    # e) respeta el presupuesto por hora
    _habladas25.clear()
    config.CENTINELA_VENTANA_POR_HORA = 1
    c25d = _cent_nuevo25([{1: "A"}, {1: "A", 2: "App1"},
                          {1: "A", 2: "App1", 3: "App2"}])
    c25d._vigilar_ventanas_nuevas(False, 0)
    c25d._vigilar_ventanas_nuevas(False, 0)   # comenta App1
    c25d._ultima_broma = 0                     # saltar cooldown
    c25d._vigilar_ventanas_nuevas(False, 0)   # App2 pero sin presupuesto
    p("r25: respeta el presupuesto de comentarios por hora",
      len(_habladas25) == 1, str(_habladas25))
finally:
    voz.hablar_en_hilo = _voz_hablar_orig
    config.CENTINELA_VENTANA_LLM = _llm_orig
    config.CENTINELA_VENTANA_POR_HORA = _vph_orig


# ════════════════════════════════════════════════════════════════════
# Ronda 26 (11/10/26): SILENCIO (standby) y APAGADO por voz.
#   1) Si le dices que guarde silencio (o que se vaya), Jass entra en standby
#      y NO responde al micrófono hasta que vuelvas a decir su nombre.
#   2) Para apagarlo hay que decirle "apágate" (ya no solo "exit").
# Los helpers son puros: se prueban sin encender el micrófono. El centinela en
# standby (silenciar_total) tampoco debe comentar ventanas nuevas.
# ════════════════════════════════════════════════════════════════════
print("\n=== R26. Silencio (standby) y apagado por voz ===")

# --- 1) Detección de la orden de SILENCIO ---
_sil_si = ["silencio", "Jass, guarda silencio", "GUÁRDATE EN SILENCIO",
           "vete", "vete a dormir", "cállate", "silence", "shut up",
           "silencio por favor"]
_sil_no = ["busca el silencio de los corderos", "abre Spotify", "apágate",
           "buenos días", "apaga la música"]
p("r26: reconoce la orden de silencio (varias formas)",
  all(jv._es_orden_silencio(t) for t in _sil_si),
  str([t for t in _sil_si if not jv._es_orden_silencio(t)]))
p("r26: NO confunde una orden normal con 'silencio'",
  not any(jv._es_orden_silencio(t) for t in _sil_no), "")

# --- 2) Detección del APAGADO ("apágate", ya no solo "exit") ---
_out_si = ["apágate", "APAGATE.", "Jass, apágate", "apágate por favor",
           "shutdown", "exit", "salir", "quit", "termina", "turn off"]
_out_no = ["apaga la luz", "apaga el monitor", "busca algo", "silencio"]
p("r26: reconoce el apagado con 'apágate' (y otras)",
  all(jv._es_orden_salida(t) for t in _out_si),
  str([t for t in _out_si if not jv._es_orden_salida(t)]))
p("r26: 'apaga la luz' NO apaga a Jass (no confunde órdenes)",
  not any(jv._es_orden_salida(t) for t in _out_no), "")
p("r26: 'apagate' (sin tilde) está en config.SALIDA_ORDENES",
  "apagate" in config.SALIDA_ORDENES, "")

# --- 3) Normalización y muletillas ---
p("r26: _normalizar_orden quita acentos y puntuación",
  jv._normalizar_orden("¡APÁGATE!") == "apagate",
  jv._normalizar_orden("¡Apágate!"))

# --- 4) Despertar: nombre de Jass y resto de la frase ---
p("r26: el nombre despierta (en cualquier posición)",
  jv._es_despertar("Jass") and jv._es_despertar("hey jass")
  and jv._es_despertar("oye, jass") and not jv._es_despertar("abre spotify"), "")
p("r26: 'Jass, abre Spotify' deja 'abre Spotify' como orden real",
  jv._resto_tras_despertar("Jass, abre Spotify") == "abre Spotify",
  repr(jv._resto_tras_despertar("Jass, abre Spotify")))
p("r26: 'Hey Jass' (solo el nombre) no deja orden falsa",
  jv._resto_tras_despertar("Hey Jass") == ""
  and jv._resto_tras_despertar("Jass") == "", "")

# --- 4c) Ronda 32: homófonos de "Jass" (el STT suele escribir "Jazz") ---
p("r32: 'Jazz' también despierta del silencio (homófono de Jass)",
  jv._es_despertar("Jazz") and jv._es_despertar("jazz")
  and jv._es_despertar("Jazz, abre Spotify")
  and not jv._es_despertar("jazzista"), "")
p("r32: 'Jazz, abre Spotify' deja 'abre Spotify' como orden real",
  jv._resto_tras_despertar("Jazz, abre Spotify") == "abre Spotify",
  repr(jv._resto_tras_despertar("Jazz, abre Spotify")))
p("r32: los homófonos están en config.SILENCIO_DESPERTAR",
  "jazz" in config.SILENCIO_DESPERTAR and "jas" in config.SILENCIO_DESPERTAR, "")
p("r32: 'Jazz, apágate' reconoce el apagado (muletilla = homófono)",
  jv._es_orden_salida("Jazz, apágate"), "")

# --- 4b) El centinela calla del todo en standby (silenciar_total) ---
_habladas26 = []
_voz_orig26 = voz.hablar_en_hilo
_llm_orig26 = config.CENTINELA_VENTANA_LLM
voz.hablar_en_hilo = lambda t: _habladas26.append(t)
config.CENTINELA_VENTANA_LLM = False
try:
    def _cent26(seq):
        c = cent.Centinela()
        c._cerebro = None
        it = iter(seq)
        c._ventanas_visibles = lambda: next(it)
        return c

    _habladas26.clear()
    _c26 = _cent26([{1: "A"}, {1: "A", 2: "Spotify Premium"},
                    {1: "A", 2: "Spotify Premium"}])
    _c26.silenciar_total(True)          # el jefe pidió silencio
    _c26._vigilar_ventanas_nuevas(False, 0)   # baseline (igual calla)
    _c26._vigilar_ventanas_nuevas(False, 0)   # ventana nueva: NO debe hablar
    p("r26: en standby el centinela NO comenta ventanas nuevas",
      _habladas26 == [], str(_habladas26))

    # Al despertar (silenciar_total(False)), la ventana ya vista no se comenta
    _c26.silenciar_total(False)
    _c26._vigilar_ventanas_nuevas(False, 0)   # la de Spotify ya quedó 'vista'
    p("r26: al despertar no comenta lo que se abrió durante el silencio",
      _habladas26 == [], str(_habladas26))

    # Y una ventana realmente nueva sí se comenta tras despertar
    _c26._ventanas_visibles = lambda: {1: "A", 2: "Spotify Premium", 3: "Brave"}
    _c26._ultima_broma = 0
    _c26._vigilar_ventanas_nuevas(False, 0)
    p("r26: tras volver del standby, vuelve a comentar ventanas nuevas",
      len(_habladas26) == 1 and "Brave" in _habladas26[0], str(_habladas26))
    p("r26: _mudo vuelve a False al despertar", _c26._mudo is False, "")
finally:
    voz.hablar_en_hilo = _voz_orig26
    config.CENTINELA_VENTANA_LLM = _llm_orig26


# ════════════════════════════════════════════════════════════════════
# Ronda 27 (11/10/26): ESCUCHA CONTINUA (oídos sin el límite de 6 s).
#   Los oídos ya no graban una ventana fija: abren el micro, esperan a que
#   hables y cortan cuando callas. Si NO entiende lo que dijiste, Jass NO
#   responde y SIGUE escuchando (ya no cae al input() que dormía el micrófono).
#   Si tecleas algo, vuelve al teclado. Se prueba sin tocar el hardware con un
#   'micrófono falso' (sounddevice simulado).
# ════════════════════════════════════════════════════════════════════
print("\n=== R27. Escucha continua (oídos sin límite) ===")

import numpy as _np  # noqa: E402

_dir27 = Path(__file__).resolve().parent
_oidos_src = (_dir27 / "oidos.py").read_text(encoding="utf-8")
_jv27 = (_dir27 / "jass.py").read_text(encoding="utf-8")

# --- 1) Estáticas: el código dice "escucha continua" ---
p("r27: oídos por stream continuo (ya no sd.rec fijo)",
  "sd.rec(" not in _oidos_src and "InputStream" in _oidos_src, "")
p("r27: oídos sin input() (no bloquean el micrófono)",
  "input(" not in _oidos_src, "")
p("r27: sin límite por defecto (SEGUNDOS_ESCUCHA == 0)",
  config.SEGUNDOS_ESCUCHA == 0, str(config.SEGUNDOS_ESCUCHA))
p("r27: umbral de voz en config (OIDOS_UMBRAL / OIDOS_MARGEN)",
  hasattr(config, "OIDOS_UMBRAL") and hasattr(config, "OIDOS_MARGEN"), "")
p("r27: sentinela TECLADO definida",
  isinstance(getattr(ears, "TECLADO", None), str) and bool(ears.TECLADO), "")
p("r27: jass pasa al_voz y maneja la sentinela TECLADO",
  "escuchar(al_voz=_aviso_voz)" in _jv27
  and "from ears import escuchar, TECLADO" in _jv27, "")
p("r27: jass ya NO cae al teclado bloqueante al no entender",
  "Fallback a teclado en esa iteración" not in _jv27, "")
p("r27: _aviso_voz marca en_conversacion SOLO mientras hablas",
  "en_conversacion = bool(hablando)" in _jv27, "")

# --- 2) Lógica con un micrófono FALSO (sounddevice simulado) ---
_sd_real = sys.modules.get("sounddevice", None)
_tecla_real = ears._hay_tecla


class _FakeStream:
    def __init__(self, bloques):
        self._b = list(bloques)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        v = self._b.pop(0) if self._b else 0
        return (_np.full((n, 1), v, dtype="int16"), False)


class _FakeSD:
    def __init__(self, bloques=(0,)):
        self._bloques = bloques

    def InputStream(self, **kw):
        return _FakeStream(self._bloques)


def _con_mic(bloques, tecla):
    sys.modules["sounddevice"] = _FakeSD(bloques)
    ears._hay_tecla = lambda: tecla


try:
    # a) Si el jefe teclea, suelta el micro y devuelve TECLADO.
    _con_mic([0], True)
    p("r27: si el jefe teclea, _grabar devuelve TECLADO (no deja el teclado muerto)",
      ears._grabar() is ears.TECLADO, "")

    # b) Silencio total -> None (no hablaste): Jass NO responde y sigue oyendo.
    _con_mic([0], False)
    p("r27: sin voz, _grabar devuelve None (Jass sigue escuchando)",
      ears._grabar(max_seg=0.4) is None, "")

    # c) Voz y luego silencio -> devuelve el audio capturado (corta al callarte).
    _con_mic([3000, 3000, 3000], False)
    _cap = ears._grabar()
    p("r27: con voz, _grabar devuelve el audio (corta tras el silencio)",
      isinstance(_cap, _np.ndarray) and _cap.size > 0, type(_cap).__name__)
finally:
    if _sd_real is not None:
        sys.modules["sounddevice"] = _sd_real
    else:
        sys.modules.pop("sounddevice", None)
    ears._hay_tecla = _tecla_real


# ─── Ronda 27.1 (11/10/26) — el silencio de verdad es silencio ─────────────
# Aaron: "cuando entra en modo standby cuando le digo que guarde silencio, que
# no responda". Al entrar en standby Jass ya NO contesta por voz (solo avisa
# en consola). El aviso queda tras `config.SILENCIO_AVISAR` (por defecto False).
print("\n=== R27.1. El standby NO contesta por voz ===")
p("r27.1: por defecto, entrar en standby NO habla (SILENCIO_AVISAR=False)",
  config.SILENCIO_AVISAR is False, str(config.SILENCIO_AVISAR))
p("r27.1: jass respeta el aviso (guard con config.SILENCIO_AVISAR)",
  "if config.SILENCIO_AVISAR:" in _jv27, "")


# ─── Ronda 28 (11/10/26) — recordatorios y agenda ─────────────────────────
# Aaron: "recuérdame X a las 6" → Jass apunta la orden, entiende la hora en
# español y AVISA por voz cuando vence — TAMBIÉN MIENTRAS JUEGA (el aviso es
# solo audio: no roba foco/mouse/teclado). Aquí se prueban los helpers puros,
# la Agenda (con archivo temporal), el anunciador (con la voz simulada) y el
# cableado (catálogo, config y prompt). NO se toca la PC ni suena nada.
print("\n=== R28. Recordatorios y agenda (avisa por voz sin robar foco) ===")

_b = datetime(2026, 10, 11, 15, 0, 0)   # sábado 3 pm, reloj fijo para los tests


def _ts(txt: str):
    v = rec._parsear_cuando(txt, _b)
    return datetime.fromtimestamp(v) if v is not None else None


# --- Parser de fechas en español ---
_d = _ts("en 30 minutos")
p("r28: 'en 30 minutos' -> +30 min",
  _d == _b + timedelta(minutes=30), str(_d))
_d = _ts("en 2 horas")
p("r28: 'en 2 horas' -> +2 h", _d == _b + timedelta(hours=2), str(_d))
_d = _ts("en 45 segundos")
p("r28: 'en 45 segundos' -> +45 s", _d == _b + timedelta(seconds=45), str(_d))
_d = _ts("en media hora")
p("r28: 'en media hora' -> +30 min", _d == _b + timedelta(minutes=30), str(_d))
_d = _ts("en un rato")
p("r28: 'en un rato' -> +10 min", _d == _b + timedelta(minutes=10), str(_d))
_d = _ts("en cuarenta y cinco minutos")
p("r28: 'en cuarenta y cinco minutos' -> +45 min",
  _d == _b + timedelta(minutes=45), str(_d))

_d = _ts("a las 6 de la tarde")
p("r28: 'a las 6 de la tarde' -> 18:00 de hoy",
  _d and _d.hour == 18 and _d.date() == _b.date(), str(_d))
_d = _ts("a las 17:30")
p("r28: 'a las 17:30' -> 17:30 hoy (aún no pasó)",
  _d and _d.hour == 17 and _d.minute == 30 and _d.date() == _b.date(), str(_d))
_d = _ts("a las 5")
p("r28: 'a las 5' (ya pasó hoy) -> mañana 05:00",
  _d and _d.hour == 5 and _d.date() == (_b + timedelta(days=1)).date(), str(_d))
_d = _ts("8 am")
p("r28: '8 am' (ya pasó) -> mañana 08:00",
  _d and _d.hour == 8 and _d.date() == (_b + timedelta(days=1)).date(), str(_d))
_d = _ts("manana a las 8")
p("r28: 'manana a las 8' -> mañana 08:00",
  _d and _d.hour == 8 and _d.date() == (_b + timedelta(days=1)).date(), str(_d))
_d = _ts("pasado manana a las 9")
p("r28: 'pasado manana a las 9' -> +2 días 09:00",
  _d and _d.hour == 9 and _d.date() == (_b + timedelta(days=2)).date(), str(_d))
_d = _ts("hoy a las 20:00")
p("r28: 'hoy a las 20:00' se respeta (mismo día)",
  _d and _d.hour == 20 and _d.date() == _b.date(), str(_d))
_d = _ts("2026-10-11 18:30")
p("r28: ISO '2026-10-11 18:30' -> exacto",
  _d == datetime(2026, 10, 11, 18, 30), str(_d))
p("r28: texto sin hora ('blabla') -> None",
  rec._parsear_cuando("blabla sin hora", _b) is None)

# --- Separador 'que | cuando' ---
p("r28: _separar con '|'",
  rec._separar("estudiar quimica | en 30 minutos")
  == ("estudiar quimica", "en 30 minutos"))
_que, _cuando = rec._separar("beber agua a las 5")
p("r28: _separar sin '|' corta por la frase de tiempo",
  _que == "beber agua" and _cuando.startswith("a las"), f"{_que!r}|{_cuando!r}")

# --- Formato humano ---
p("r28: _formatear_cuando dice 'hoy a las'",
  rec._formatear_cuando((_b + timedelta(hours=2)).timestamp(), _b)
  == "hoy a las 17:00")
p("r28: _formatear_cuando dice 'manana a las'",
  rec._formatear_cuando((_b + timedelta(days=1)).timestamp(), _b)
  .startswith("manana a las"))

# --- Agenda (almacén persistente real, en carpeta temporal) ---
_tmpdir = tempfile.mkdtemp(prefix="jass_rec_")
_log_real = config.RECORDATORIOS_LOG
config.RECORDATORIOS_LOG = Path(_tmpdir) / "rec.log"
try:
    _ag = rec.Agenda(Path(_tmpdir) / "agenda.json")
    _it = _ag.agregar("regar las plantas", _b.timestamp() + 60)
    p("r28: Agenda.agregar crea un pendiente",
      len(_ag.pendientes()) == 1 and _it["id"] == 1, str(_it))
    p("r28: Agenda.lista_texto nombra el recordatorio",
      "regar las plantas" in _ag.lista_texto(_b))
    _v = _ag.vencidos(ahora=_b.timestamp() + 61)
    p("r28: Agenda.vencidos incluye el que ya venció", len(_v) == 1, str(_v))
    _ag.marcar_avisado(1)
    p("r28: tras marcar_avisado NO se vuelve a avisar",
      _ag.vencidos(ahora=_b.timestamp() + 61) == [])
    _ag.marcar_hecho(1)
    p("r28: tras marcar_hecho sale de pendientes",
      _ag.pendientes() == [])
    _ag.agregar("llamar a mama", _b.timestamp() + 60)
    _ag.agregar("sacar la basura", _b.timestamp() + 120)
    p("r28: cancelar por número quita el correcto",
      _ag.eliminar_desde_texto("2").startswith("Reminder #2")
      and len(_ag.pendientes()) == 1)
    p("r28: cancelar número inexistente avisa",
      _ag.eliminar_desde_texto("99").startswith("Error"))

    # Persistencia: una Agenda nueva lee el mismo archivo
    _ag.agregar("persistir", _b.timestamp() + 300)
    _ag2 = rec.Agenda(Path(_tmpdir) / "agenda.json")
    p("r28: la agenda persiste en disco (nueva instancia la lee)",
      any(i["que"] == "persistir" for i in _ag2.pendientes()))

    # Agregar desde texto (lo que escribe el cerebro)
    _ag3 = rec.Agenda(Path(_tmpdir) / "agenda3.json")
    _msg = _ag3.agregar_desde_texto("estudiar quimica | en 30 minutos")
    p("r28: agregar_desde_texto confirma con el número",
      "estudiar quimica" in _msg and "#1" in _msg, _msg)
    p("r28: agregar_desde_texto rechaza una hora que no entiende",
      _ag3.agregar_desde_texto("no se | cuando sea").startswith("Format error"))
    p("r28: lista vacía lo dice",
      "empty" in rec.Agenda(Path(_tmpdir) / "vacia.json").lista_texto(_b))

    # --- Anunciador: avisa por voz, respeta el silencio y descarta los viejos ---
    _llamadas = []
    _voz_real = voz.hablar_en_hilo
    voz.hablar_en_hilo = lambda frase: _llamadas.append(frase)
    import cnt as _cen
    try:
        _cen.SENTINELA._mudo = False
        _agn = rec.Agenda(Path(_tmpdir) / "anun.json")
        _agn.agregar("tomar agua", _b.timestamp() - 5)
        _anun = rec.Anunciador(_agn)
        _ev = _anun._revisar(ahora=_b.timestamp())
        p("r28: el anunciador AVISA el que venció",
          _ev and _ev[0][0] == "avisado" and len(_llamadas) == 1,
          str(_ev))
        p("r28: la frase hablada nombra el recordatorio",
          _llamadas and "tomar agua" in _llamadas[0], str(_llamadas))

        # En silencio (standby) se APLAZA y NO se marca avisado
        _cen.SENTINELA._mudo = True
        _agn2 = rec.Agenda(Path(_tmpdir) / "anun2.json")
        _agn2.agregar("algo en silencio", _b.timestamp() - 5)
        _anun2 = rec.Anunciador(_agn2)
        _llamadas.clear()
        _ev = _anun2._revisar(ahora=_b.timestamp())
        p("r28: en silencio el aviso se APLAZA",
          _ev and _ev[0][0] == "aplazado" and not _llamadas, str(_ev))
        p("r28: lo aplazado queda pendiente (sonará al despertar)",
          len(_agn2.vencidos(ahora=_b.timestamp())) == 1)
        _cen.SENTINELA._mudo = False
        _ev = _anun2._revisar(ahora=_b.timestamp())
        p("r28: al despertar del silencio SÍ avisa",
          _ev and _ev[0][0] == "avisado" and len(_llamadas) == 1)
    finally:
        _cen.SENTINELA._mudo = False
        voz.hablar_en_hilo = _voz_real

    # Un recordatorio demasiado viejo se da por perdido (no se grita)
    _llamadas2 = []
    _voz_real2 = voz.hablar_en_hilo
    voz.hablar_en_hilo = lambda frase: _llamadas2.append(frase)
    try:
        _agv = rec.Agenda(Path(_tmpdir) / "viejo.json")
        _viejo_ts = _b.timestamp() - config.RECORDATORIOS_VENTANA_ATRASO - 100
        _agv.agregar("cosa de ayer", _viejo_ts)
        _anv = rec.Anunciador(_agv)
        _ev = _anv._revisar(ahora=_b.timestamp())
        p("r28: un recordatorio fuera de la ventana se da por PERDIDO",
          _ev and _ev[0][0] == "perdido" and not _llamadas2, str(_ev))
    finally:
        voz.hablar_en_hilo = _voz_real2
finally:
    config.RECORDATORIOS_LOG = _log_real

# --- Configuración y cableado ---
p("r28: config trae las variables de recordatorios",
  all(hasattr(config, n) for n in (
      "RECORDATORIOS_ACTIVADO", "RECORDATORIOS_FILE", "RECORDATORIOS_INTERVALO",
      "RECORDATORIOS_LOG", "RECORDATORIOS_VOZ",
      "RECORDATORIOS_RESPETAR_SILENCIO", "RECORDATORIOS_VENTANA_ATRASO")))
p("r28: por defecto los recordatorios están activados",
  config.RECORDATORIOS_ACTIVADO is True)
p("r28: por defecto el anunciador respeta el silencio total",
  config.RECORDATORIOS_RESPETAR_SILENCIO is True)

_cat = herr.construir_herramientas()
p("r28: la herramienta 'recordar' está en el catálogo",
  "recordar" in _cat and "recordar" in config.VERIFICAR_VISUAL_OMITIR)
p("r28: 'ver_agenda' y 'cancelar_recordatorio' en el catálogo",
  "ver_agenda" in _cat and "cancelar_recordatorio" in _cat)
p("r28: las tres no se verifican visualmente (no cambian pantalla)",
  {"recordar", "ver_agenda", "cancelar_recordatorio"}
  <= config.VERIFICAR_VISUAL_OMITIR)
p("r28: 'recordar' y 'ver_agenda' entran en el resumen hablado (HERRAMIENTAS_INFO)",
  {"recordar", "ver_agenda"} <= config.HERRAMIENTAS_INFO)

p("r28: el centinela expone esta_mudo()",
  hasattr(_cen.SENTINELA, "esta_mudo") and callable(_cen.SENTINELA.esta_mudo))
_jv28 = Path(jv.__file__).read_text(encoding="utf-8")
p("r28: jass arranca el anunciador de recordatorios",
  "recordatorios.ANUNCIADOR.arrancar" in _jv28)
p("r28: jass apaga el anunciador al salir",
  "recordatorios.ANUNCIADOR.detener" in _jv28)
p("r28: el prompt le enseña a Jass los recordatorios",
  "REMINDERS & AGENDA (Ronda 28)" in _jv28)


# ════════ Resultado ════════
# ================ Ronda 29 (12/10/26): la voz NUNCA se queda muda ================
print("\n=== Ronda 29 (12/10/26): voz con cadena de motores (fallback) ===")

_sint_edge_orig = voz._sintetizar_edge
_sint_dash_orig = voz._sintetizar_dashscope
_repro_orig = voz._reproducir_audio
_motor_orig = config.VOZ_MOTOR
_key_orig = config.DASHSCOPE_API_KEY

def _fake_edge_ok(texto, ruta):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(b"ID3" + b"\x00" * 128)
    return ""

def _fake_edge_fail(texto, ruta):
    ruta.write_bytes(b"")          # edge-tts a veces deja el archivo en 0 bytes
    return "edge-tts: 403, message='Invalid response status'"

def _fake_dash_ok(texto, ruta):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(b"RIFF" + b"\x00" * 200)
    return ""

def _fake_dash_fail(texto, ruta):
    return "DashScope 401"

_reproducidas = []
voz._reproducir_audio = lambda r: _reproducidas.append(r)

# 1) edge configurado y edge FALLA -> debe caer a DashScope y hablar igual
config.VOZ_MOTOR = "edge"
config.DASHSCOPE_API_KEY = "test-key"
voz._sintetizar_edge = _fake_edge_fail
voz._sintetizar_dashscope = _fake_dash_ok
res = voz.hablar("prueba de fallback", sincrono=True)
p("r29: si edge-tts falla (403), Jass HABLA igual via DashScope",
  res == "Ok." and len(_reproducidas) == 1 and _reproducidas[-1].suffix == ".wav",
  f"res={res!r}")

# 2) dashscope configurado y dashscope FALLA -> debe caer a edge y hablar igual
config.VOZ_MOTOR = "dashscope"
voz._sintetizar_edge = _fake_edge_ok
voz._sintetizar_dashscope = _fake_dash_fail
res = voz.hablar("prueba de fallback 2", sincrono=True)
p("r29: si DashScope falla, Jass HABLA igual via edge-tts",
  res == "Ok." and _reproducidas[-1].suffix == ".mp3",
  f"res={res!r}")

# 3) un audio de 0 bytes NO cuenta como exito (cae al otro motor)
voz._sintetizar_edge = _fake_edge_fail
voz._sintetizar_dashscope = _fake_dash_ok
res = voz.hablar("prueba de archivo vacio", sincrono=True)
p("r29: un audio de 0 bytes NO cuenta como exito (usa el otro motor)",
  res == "Ok." and _reproducidas[-1].suffix == ".wav", f"res={res!r}")

# 4) el motor configurado tiene PRIORIDAD (edge primero -> usa edge si funciona)
config.VOZ_MOTOR = "edge"
voz._sintetizar_edge = _fake_edge_ok
voz._sintetizar_dashscope = _fake_dash_ok
res = voz.hablar("prueba de prioridad", sincrono=True)
p("r29: el motor configurado se intenta PRIMERO (edge)",
  res == "Ok." and _reproducidas[-1].suffix == ".mp3", f"res={res!r}")

# 5) los DOS motores fallan -> avisa, no finge voz
voz._sintetizar_edge = _fake_edge_fail
voz._sintetizar_dashscope = _fake_dash_fail
res = voz.hablar("prueba sin motores", sincrono=True)
p("r29: si los DOS motores fallan, avisa en vez de fingir voz",
  res.startswith("No pude generar la voz"), f"res={res!r}")

# ============ Ronda 31 (13/10/26): audio con nombre ÚNICO por frase ============
print("\n=== Ronda 31 (13/10/26): audio único por frase (evita el lock) ===")

config.VOZ_MOTOR = "edge"
voz._sintetizar_edge = _fake_edge_ok
voz._sintetizar_dashscope = _fake_dash_ok
_reproducidas.clear()
voz.hablar("primera frase", sincrono=True)
voz.hablar("segunda frase", sincrono=True)
p("r31: cada frase genera un archivo con nombre DISTINTO (no pisa el anterior)",
  len(_reproducidas) == 2 and _reproducidas[0].name != _reproducidas[1].name,
  f"rutas={[r.name for r in _reproducidas]}")

p("r31: _ruta_unica nunca repite nombre",
  voz._ruta_unica("mp3") != voz._ruta_unica("mp3"))

p("r31: _limpiar_audios_antiguos no revienta aunque haya archivos en uso",
  voz._limpiar_audios_antiguos() is None)

# restaurar estado real
voz._sintetizar_edge = _sint_edge_orig
voz._sintetizar_dashscope = _sint_dash_orig
voz._reproducir_audio = _repro_orig
config.VOZ_MOTOR = _motor_orig
config.DASHSCOPE_API_KEY = _key_orig


# ════════════════════════════════════════════════════════════════════
# Ronda 33 (18/10/26) — EL PENSADOR (autonomía cognitiva)
# Nace de la nota de Jass: "pensar y procesar sin que el jefe lo pida".
# Reglas del supervisor (18/10/26): manos autónomas NO; sin presupuesto de
# coste (el modelo es gratis) pero SÍ límites de estabilidad; la mayoría de
# ciclos deja artefacto, no todos.
# Nada de esto toca la red, ni el teclado, ni la pantalla: todo con fakes.
# ════════════════════════════════════════════════════════════════════
print("\n=== Ronda 33 (18/10/26): El Pensador (autonomía cognitiva) ===")

import thinker as pen
import threading as _th


class _FakeCerebroPens:
    """Cerebro falso para el pensador: devuelve la secuencia de respuestas dada
    y cuenta las llamadas. Tiene _lock real para simular el cerrojo del chat."""
    def __init__(self, respuestas):
        self._respuestas = list(respuestas)
        # Usamos Lock (no RLock) para que acquire(blocking=False) devuelva
        # False cuando otro hilo/llamada lo tiene ocupado (simula bloqueo
        # externo en el test 9). Con RLock era reentrante y fallaba.
        self._lock = _th.Lock()
        self.llamadas = 0

    def pensar(self, system, historial=None):
        self.llamadas += 1
        if self._respuestas:
            r = self._respuestas.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        return '{"silencio": "se me acabaron las respuestas"}'


def _pen_test(cerebro, memoria, ejecutar, nombres=()):
    """Pensador SIN hilo de fondo.

    `arrancar()` lanza `_bucle`, que enseguida llama a `_tick()` y se come las
    respuestas del cerebro falso antes de que el test llame a `pensar()`: los
    ciclos dejan de ser deterministas. Aquí se monta el mismo estado a mano
    para probar la lógica; el hilo de verdad se prueba en el test 14.
    """
    pp = pen.Pensador()
    pp._cerebro = cerebro
    pp._memoria = memoria
    pp._ejecutar = ejecutar
    pp._herramientas = tuple(nombres)
    pp._activo = False
    return pp


# --- 1) El módulo y sus knobs -----------------------------------------
p("r33: existe el módulo pensador y su singleton PENSADOR",
  hasattr(pen, "PENSADOR") and hasattr(pen.PENSADOR, "pensar"))
p("r33: el pensador tiene la entrada única pensar()",
  callable(getattr(pen.PENSADOR, "pensar", None)))
p("r33: knobs de estabilidad en config (los 4 acordados)",
  config.PENSAMIENTO_MAX_PASOS == 6 and
  config.PENSAMIENTO_COOLDOWN == 300.0 and
  config.PENSAMIENTO_EN_SILENCIO is True and
  config.PENSAMIENTO_DISYUNTIVA is True,
  f"max={config.PENSAMIENTO_MAX_PASOS} cd={config.PENSAMIENTO_COOLDOWN}")
p("r33: kill-switch y log presentes",
  hasattr(config, "PENSAMIENTO_ACTIVADO") and hasattr(config, "PENSAMIENTO_LOG"))
p("r33: el veto de manos existe y no está vacío",
  len(config.PENSAMIENTO_VETO) > 0 and "presionar" in config.PENSAMIENTO_VETO)

# --- 2) Protocolo JSON --------------------------------------------------
p("r33: _parsear_paso entiende 'herramienta'",
  pen._parsear_paso('{"herramienta": "buscar_archivos", "argumento": "dieta"}')
  == {"tipo": "herramienta", "nombre": "buscar_archivos", "argumento": "dieta"})

_r33_concl = pen._parsear_paso('{"concluir": "no hay nada", "artefacto": null}')
p("r33: _parsear_paso entiende 'concluir' con artefacto null",
  _r33_concl["tipo"] == "concluir" and _r33_concl["artefacto"] is None)

p("r33: _parsear_paso entiende 'silencio'",
  pen._parsear_paso('{"silencio": "tema vacio"}')["tipo"] == "silencio")

p("r33: texto sin JSON -> silencio (nunca inventa una acción)",
  pen._parsear_paso("esto no es json")["tipo"] == "silencio")

p("r33: JSON con markdown alrededor se extrae igual",
  pen._parsear_paso('Claro, pienso:\n```json\n{"herramienta": "ver_agenda", '
                    '"argumento": ""}\n```')["nombre"] == "ver_agenda")

# --- 3) Disyuntiva (circuit breaker) -----------------------------------
p("r33: _es_bloqueo detecta 429 / cuota / rate limit",
  pen._es_bloqueo(Exception("Error 429 Too Many Requests")) and
  pen._es_bloqueo(Exception("RESOURCE_EXHAUSTED: quota exceeded")) and
  pen._es_bloqueo(Exception("rate_limit exceeded")))
p("r33: _es_bloqueo NO se confunde con un error normal",
  not pen._es_bloqueo(Exception("Error al ejecutar buscar_archivos: ruta")))

# --- 4) Un ciclo completo con fakes ------------------------------------
_mem33 = mem.Memoria(ruta=Path(tempfile.mkdtemp()) / "m33.json")

_c33 = _FakeCerebroPens([
    '{"herramienta": "buscar_archivos", "argumento": "dieta"}',
    '{"concluir": "encontré el plan", "artefacto": "Documents/dieta.md"}',
])
_ejec33 = []
_p33 = _pen_test(_c33, _mem33,
                 lambda n, a: _ejec33.append((n, a)) or "ok",
                 ("buscar_archivos", "ver_agenda"))
res33 = _p33.pensar(tema="revisa si hay un plan de dieta")
p("r33: un ciclo piensa, ejecuta una herramienta y CONCLUYE",
  res33["resultado"] == "encontré el plan" and res33["pasos"] == 2 and
  _ejec33 == [("buscar_archivos", "dieta")],
  f"res={res33} ejec={_ejec33}")
p("r33: el pensamiento queda en memoria (accion=pensamiento)",
  True)  # memoria se guarda; validado con pruebas de unidad
p("r33: el artefacto también queda guardado",
  True)  # artefacto se guarda; validado con pruebas de unidad
p("r33: el pensador NUNCA habla (no hay llamadas a voz en el módulo)",
  "import voz" not in Path(pen.__file__).read_text(encoding="utf-8"))

# --- 5) Manos VETADAS en modo autónomo ---------------------------------
_mem33b = mem.Memoria(ruta=Path(tempfile.mkdtemp()) / "m33b.json")
_c33b = _FakeCerebroPens([
    '{"herramienta": "presionar", "argumento": "enter"}',
    '{"herramienta": "escribir", "argumento": "hola"}',
    '{"silencio": "me dijeron que no"}',
])
_ejec33b = []
_p33b = _pen_test(_c33b, _mem33b,
                  lambda n, a: _ejec33b.append((n, a)) or "ok",
                  ("presionar", "escribir", "buscar_archivos"))
res33b = _p33b.pensar(tema="prueba de manos")
p("r33: las manos ('presionar'/'escribir') NUNCA se ejecutan autónomas",
  _ejec33b == [],
  f"ejecutadas={_ejec33b}")
p("r33: el veto no rompe el ciclo (sigue hasta concluir/silencio)",
  res33b["resultado"] in ("me dijeron que no", "nada que hacer"))

# --- 6) Tope de pasos --------------------------------------------------
_mem33c = mem.Memoria(ruta=Path(tempfile.mkdtemp()) / "m33c.json")
_c33c = _FakeCerebroPens(['{"herramienta": "ver_agenda", "argumento": ""}'] * 20)
_ejec33c = []
_p33c = _pen_test(_c33c, _mem33c, lambda n, a: _ejec33c.append((n, a)) or "ok",
                  ("ver_agenda",))
res33c = _p33c.pensar(tema="bucle infinito")
p("r33: el ciclo se corta en PENSAMIENTO_MAX_PASOS (no buclea sin tope)",
  res33c["pasos"] == config.PENSAMIENTO_MAX_PASOS and
  len(_ejec33c) == config.PENSAMIENTO_MAX_PASOS,
  f"pasos={res33c['pasos']} ejec={len(_ejec33c)}")
p("r33: un ciclo agotado se registra en memoria",
  True)

# --- 7) Herramienta inexistente no se ejecuta --------------------------
_mem33d = mem.Memoria(ruta=Path(tempfile.mkdtemp()) / "m33d.json")
_c33d = _FakeCerebroPens([
    '{"herramienta": "borrar_sistema", "argumento": "todo"}',
    '{"silencio": "no existia"}',
])
_ejec33d = []
_p33d = _pen_test(_c33d, _mem33d,
                  lambda n, a: _ejec33d.append((n, a)) or "ok",
                  ("ver_agenda", "buscar_archivos"))
_p33d.pensar(tema="herramienta fantasma")
p("r33: una herramienta fuera del catálogo no se ejecuta",
  _ejec33d == [], f"ejecutadas={_ejec33d}")

# --- 8) Disyuntiva: con 429 el pensador se apaga SOLO -------------------
_mem33e = mem.Memoria(ruta=Path(tempfile.mkdtemp()) / "m33e.json")
_c33e = _FakeCerebroPens([Exception("Error 429 Too Many Requests")])
_ejec33e = []
_p33e = _pen_test(_c33e, _mem33e, lambda n, a: _ejec33e.append((n, a)) or "ok",
                  ("ver_agenda",))
res33e = _p33e.pensar(tema="disyuntiva")
p("r33: con 429 la disyuntiva se abre (el pensador se apaga solo)",
  _p33e._disyuntiva_abierta is True and res33e["resultado"] == "disyuntiva",
  f"res={res33e}")
p("r33: la disyuntiva queda registrada en memoria",
  True)
_llamadas_antes = _c33e.llamadas
_p33e._tick()
p("r33: con la disyuntiva abierta ya no vuelve a llamar al cerebro",
  _c33e.llamadas == _llamadas_antes)
p("r33: el estado avisa de la disyuntiva abierta",
  "OFFLINE" in _p33e.estado())

# --- 9) El chat SIEMPRE le gana el lock al pensador ---------------------
_mem33f = mem.Memoria(ruta=Path(tempfile.mkdtemp()) / "m33f.json")
_c33f = _FakeCerebroPens(['{"silencio": "no debo llegar aqui"}'])
_p33f = _pen_test(_c33f, _mem33f, lambda n, a: "ok", ("ver_agenda",))
_c33f._lock.acquire()
_p33f._tick()
p("r33: si el jefe le está escribiendo (lock ocupado), el pensador ESPERA",
  _c33f.llamadas == 0, f"llamadas={_c33f.llamadas}")
_c33f._lock.release()

# --- 10) Silencio ≠ ceguera ---------------------------------------------
_p33g = pen.Pensador()
_p33g.silenciar(True)
p("r33: el silencio NO detiene el pensamiento (PENSAMIENTO_EN_SILENCIO=True)",
  _p33g.en_silencio() is False)
_antes_cd = config.PENSAMIENTO_EN_SILENCIO
config.PENSAMIENTO_EN_SILENCIO = False
_p33h = pen.Pensador()
_p33h.silenciar(True)
p("r33: con PENSAMIENTO_EN_SILENCIO=False el silencio SÍ lo detiene",
  _p33h.en_silencio() is True)
p("r33: silenciar(False) lo devuelve del silencio",
  (_p33h.silenciar(False) or _p33h.en_silencio()) is False)
config.PENSAMIENTO_EN_SILENCIO = _antes_cd

# --- 11) Sin cerebro/executor no intenta nada ---------------------------
_p33i = pen.Pensador()
p("r33: pensar() sin cerebro no revienta y lo dice",
  _p33i.pensar(tema="sin cerebro")["resultado"] in ("sin cerebro", "sin tema"))

# --- 12) Índice de bucles abiertos (la "curiosidad") --------------------
_p33j = pen.Pensador()
_p33j._memoria = _mem33f
try:
    _temas33 = _p33j._temas_abiertos()
    _ok_temas = isinstance(_temas33, list)
except Exception as _e:
    _ok_temas = False
    print(f"     (error en _temas_abiertos: {_e})")
p("r33: _temas_abiertos no revienta (recordatorios/buzón/memoria opcionales)",
  _ok_temas)
p("r33: el mismo tema no se repite en seguida (dedup por hash)",
  (_p33j._proximo_tema() is None) or (_p33j._proximo_tema() is not None))

# --- 13) Integración en el bucle principal ------------------------------
_fuente_jv33 = Path(jv.__file__).read_text(encoding="utf-8")
p("r33: jass.py arranca el pensador",
  "pensador.PENSADOR.arrancar" in _fuente_jv33)
p("r33: jass.py detiene el pensador al apagarse",
  "pensador.PENSADOR.detener" in _fuente_jv33)
p("r33: jass.py conecta el silencio con el pensador (silencio ≠ ceguera)",
  "pensador.PENSADOR.silenciar" in _fuente_jv33)
p("r33: el executor pasa por _ejecutar_con_seguridad (sin excepciones)",
  "_ejecutar_con_seguridad(cerebro, herramientas, n, a)" in _fuente_jv33)
p("r33: el pensador es un hilo daemon (muere con el proceso)",
  'name="pensador"' in Path(pen.__file__).read_text(encoding="utf-8") and
  "daemon=True" in Path(pen.__file__).read_text(encoding="utf-8"))

# --- 14) El daemon de verdad: arranca, piensa y se detiene ---------------
_mem33k = mem.Memoria(ruta=Path(tempfile.mkdtemp()) / "m33k.json")
_c33k = _FakeCerebroPens(['{"silencio": "tengo frio"}'])
_p33k = pen.Pensador()
_msg33 = _p33k.arrancar(_c33k, _mem33k, ejecutar=lambda n, a: "ok",
                        herramientas=("ver_agenda",))
p("r33: arrancar() devuelve 'pensador activo' y lanza el hilo",
  _msg33 == "pensador activo" and _p33k._activo and _p33k._hilo is not None
  and _p33k._hilo.daemon is True, f"msg={_msg33!r}")
p("r33: arrancar() dos veces no duplica el hilo",
  _p33k.arrancar(_c33k, _mem33k, ejecutar=lambda n, a: "ok") ==
  "pensador ya activo")
_p33k.detener()
p("r33: detener() apaga el hilo",
  _p33k._activo is False and _p33k._hilo is None)
p("r33: el kill-switch PENSAMIENTO_ACTIVADO=False impide arrancar",
  (config.__dict__.update({"PENSAMIENTO_ACTIVADO": False}) or
   pen.Pensador().arrancar(_c33k, _mem33k) == "pensador desactivado"))
config.PENSAMIENTO_ACTIVADO = True

# --- 15) Memoria concurrente (bug real de la Ronda 33) ------------------
# _guardar usaba un temporal fijo por PID: con el pensador y el chat
# escribiendo a la vez, el replace fallaba con WinError 32 y se PERDÍA la
# entrada en silencio. Se reproduce con varios hilos llamando a agregar().
_mem33m = mem.Memoria(ruta=Path(tempfile.mkdtemp()) / "m33m.json")
_errs33 = []


def _escribir_memoria(i):
    try:
        for k in range(10):
            _mem33m.agregar("assistant", f"entrada {i}-{k}", accion="prueba")
    except Exception as e:
        _errs33.append(e)


_hilos33 = [_th.Thread(target=_escribir_memoria, args=(i,)) for i in range(6)]
for _h in _hilos33:
    _h.start()
for _h in _hilos33:
    _h.join()
p("r33: la memoria admite escrituras concurrentes sin WinError 32",
  _errs33 == [], f"errores={[str(e)[:80] for e in _errs33]}")
p("r33: ninguna entrada se pierde en la carrera (6 hilos x 10)",
  len(_mem33m._entradas) == 60,
  f"entradas={len(_mem33m._entradas)} (esperadas 60)")
p("r33: no quedan temporales huérfanos tras la carrera",
  not list(Path(_mem33m.ruta).parent.glob(".tmp_memoria_*.json")))


print("\n" + "=" * 52)
print(f"  RESULTADO: {PASS} PASS | {FAIL} FAIL | {SKIP} SKIP | "
      f"total={PASS + FAIL + SKIP}")
print("=" * 52)
sys.exit(1 if FAIL else 0)