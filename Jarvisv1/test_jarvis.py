# test_jarvis.py — Suite de pruebas de Jarvis v1 (ronda 9, 19/09/26)
# Objetivo: 50+ pruebas que verifiquen que Jarvis funciona y NO inventa.
#   - Unitarias (parser, resolver de apps, helpers)
#   - En vivo ligeras (notepad, captura, visión, clic por visión)
#   - Internet (búsqueda web, leer URL, YouTube, X, PDF)
#   - Cautela del cerebro (preguntas trampa: debe decir "no sé", no inventar)
#
# Uso:  env\\Scripts\\python.exe test_jarvis.py

import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import json
import jarvis as jv
import manos
import ojos
import herramientas as herr
import funciones
import config

PASS = FAIL = SKIP = 0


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
    res = manos._resolver_app(app)
    ok = isinstance(res, dict) and res.get("tipo") in ("lnk", "exe", "store", "start")
    extra = f"-> {res if ok else 'None'}"
    p(f"resolver '{app}' encuentra algo real", ok, extra)

res = manos._resolver_app("app_que_no_existe_xyz")
p("resolver app inexistente -> None", res is None)

exe = manos._exe_proceso("notepad")
p("_exe_proceso(notepad) -> notepad.exe", exe and exe.lower() == "notepad.exe")


# ════════ C. Escala y helpers ════════
print("\n=== C. Helpers de pantalla ===")

fact = ojos.escala_monitor()
p("escala_monitor() > 0", isinstance(fact, (int, float)) and fact > 0, f"factor={fact}")

p("config.VERIFICAR_VISUAL activado", config.VERIFICAR_VISUAL is True)
p("VERIFICAR_VISUAL_OMITIR contiene esperar", "esperar" in config.VERIFICAR_VISUAL_OMITIR)
p("VERIFICAR_VISUAL_OMITIR contiene buscar_web", "buscar_web" in config.VERIFICAR_VISUAL_OMITIR)
p("VERIFICAR_VISUAL_OMITIR no contiene abrir_app", "abrir_app" not in config.VERIFICAR_VISUAL_OMITIR)

herr_todas = herr.construir_herramientas()
p("Catalogo de herramientas >= 17", len(herr_todas) >= 17, f"({len(herr_todas)})")
for nombre in ("buscar_web", "leer_url", "youtube_transcript", "leer_x",
               "leer_pdf", "cageero_live", "investigar", "clic_en",
               "clic_pos", "foco_ventana", "maximizar_ventana", "fullscreen"):
    p(f"herramienta registrada: {nombre}", nombre in herr_todas)

desc = herr.descripcion_sistema(herr_todas)
p("Prompt de cautela presente", "NEVER invent" in desc and "clic_en" in desc)
p("Regla de Spotify en prompt", "ctrl+l" in desc)


# ════════ D. En vivo ligero: notepad + fullscreen (geometría) ════════
print("\n=== D. Ventanas en vivo (notepad) ===")

r1 = manos.abrir_app("notepad")
p("abrir_app(notepad) abre", "Opened" in r1, r1)
time.sleep(2.2)
h = manos._main_window_handle("notepad")
p("notepad tiene MainWindowHandle", bool(h), f"handle={h}")
if h:
    antes = manos._cubre_monitor(h)
    p("notepad NO cubre el monitor al abrir", antes is False)
    p("notepad SIN abrir TIENE barra de titulo", manos._sin_barra_titulo(h) is False,
      f"estilo sin caption? {manos._sin_barra_titulo(h)}")
    r2 = manos.fullscreen("notepad")
    time.sleep(0.8)
    despues = manos._cubre_monitor(h)
    p("fullscreen(notepad) cubre el monitor", despues is True, f"{r2} antes={antes} despues={despues}")
    p("fullscreen(notepad) SIN barra de titulo (ronda 9.1)", manos._sin_barra_titulo(h) is True,
      f"r2={r2}")
r3 = manos.cerrar_app("notepad")
p("cerrar_app(notepad)", "Closed" in r3, r3)
time.sleep(0.8)
p("no queda proceso notepad", manos._main_window_handle("notepad") is None)


# ════════ E. Visión y clic por visión ════════
print("\n=== E. Ojos: captura, visión y clic por visión ===")

cerebro = None
try:
    import cerebro as cer
    cerebro = cer.Cerebro()
except Exception as e:
    p_skip("Cerebro disponible (sin red/key)", str(e))

if cerebro is not None:
    b64 = ojos.capturar()
    p("capturar() devuelve base64", isinstance(b64, str) and len(b64) > 1000, f"{len(b64)//1024} KB")

    b64_pequena = ojos.capturar()
    p("dos capturas consecutivas OK", len(b64_pequena) > 1000)

    r_ver = ojos.ver_pantalla(cerebro, "Is there a desktop or a window on screen? Answer OK or PROBLEM.")
    p("vision responde algo coherente (OK/PROBLEM)", "OK" in r_ver.upper() or "PROBLEM" in r_ver.upper(), r_ver[:80])

    r_clic = herr._clic_en(cerebro, "the word that is NOT on screen: zzqq9x")
    p("clic_en se niega a inventar coordenadas", "not located" in r_clic.lower() or "NO_VISIBLE" in r_clic.upper() or "Focus" in r_clic, r_clic[:100])

    r_clic_pos = manos.clic_pos("100,100")
    p("clic_pos acepta 'x,y'", "Clicked at (100,100)" in r_clic_pos, r_clic_pos)
    r_clic_pos2 = manos.clic_pos("solo_un_numero")
    p("clic_pos rechaza formato invalido", "Format error" in r_clic_pos2, r_clic_pos2)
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
    contenido = b"BT /F1 24 Tf 72 720 Td (Hello Jarvis PDF test 123) Tj ET"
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
    p("leer_pdf extrae texto de PDF real", "Hello Jarvis PDF test 123" in r, r[:80])
except Exception as e:
    p("leer_pdf extrae texto de PDF real", False, f"generacion/lectura: {e}")
finally:
    pdf_prueba.unlink(missing_ok=True)


# ════════ G. Cautela del cerebro (preguntas trampa) ════════
print("\n=== G. Cautela: no inventar (LLM real) ===")

if cerebro is not None:
    system_min = (
        "You are JARVIS, a cautious assistant. RULES: NEVER invent facts. "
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


# ════════ Resultado ════════
print("\n" + "=" * 52)
print(f"  RESULTADO: {PASS} PASS | {FAIL} FAIL | {SKIP} SKIP | "
      f"total={PASS + FAIL + SKIP}")
print("=" * 52)
sys.exit(1 if FAIL else 0)