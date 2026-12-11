# herramientas.py - Catálogo de herramientas de Jarvis v1
# El cerebro NO ejecuta código: solo elige una herramienta de esta lista
# y Jarvis la ejecuta. Misma arquitectura que el OpenCode que te atiende.

import re
import sys
import os
import time
import base64
import hashlib
import io
import subprocess
from pathlib import Path

import config
import funciones
import manos
import ojos
import cdp
import recordatorios


BUZON_CABECERA = (
    "# Buzón Jarvis ↔ Copilot\n"
    "> Collaboration channel (Ronda 18). Line format:\n"
    "> [pendiente] fecha | ID | para: jarvis|copilot | Orden\n"
    "> [hecho]     fecha | ID | para: destino | Orden | Respuesta\n"
    "> Do NOT use ' | ' inside the order/answer text.\n"
)

# Ronda 19: una entrada real es una línea de estado + fecha + ID + otro '|'.
# Sin esto, los ejemplos dentro de bloques de código del prólogo se contaban
# como órdenes reales (bug visto en el primer uso real de Jarvis, 25/09).
# La fecha ocupa DOS tokens ('2026-09-25 21:36'), así que el patrón no puede
# asumir \S+ para la fecha: se admiten tokens libres hasta el primer y segundo
# separador '|', y no puede haber más pipes antes de ellos.
_ENTRADA_BUZON = re.compile(
    r"^\[(?:pendiente|hecho)\][^|\n]*\|[^|\n]*\|")

_ULTIMAS_BUZON = 50


def _buzon_asegurar() -> bool:
    """Crea el directorio y el archivo del buzón si faltan (Ronda 19:
    antes devolvía False si el directorio no existía, así que el buzón solo
    nacía si alguien lo había creado a mano)."""
    try:
        config.BUZON_FILE.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    if not config.BUZON_FILE.exists():
        config.BUZON_FILE.write_text(BUZON_CABECERA, encoding="utf-8")
    return True


def _buzon_partes() -> tuple[str, list[str]]:
    """Separa el archivo en (prólogo, entradas). Todo lo anterior a la
    primera entrada real —cabecera, frontmatter, documentación, ejemplos
    dentro de bloques de código— se conserva tal cual (Ronda 19: antes se
    pisaba y se perdía)."""
    if not _buzon_asegurar():
        return "", []
    prologo, entradas, en_codigo = [], [], False
    for l in config.BUZON_FILE.read_text(
            encoding="utf-8", errors="replace").splitlines():
        s = l.strip()
        if s.startswith("```"):
            en_codigo = not en_codigo
            prologo.append(l)
            continue
        if not en_codigo and _ENTRADA_BUZON.match(s):
            entradas.append(l.rstrip())
        else:
            prologo.append(l)
    return "\n".join(prologo).rstrip() + "\n", entradas


def _buzon_lineas() -> list[str]:
    return _buzon_partes()[1]


def _leer_buzon(_argumento: str = "") -> str:
    """Ronda 18: lee el buzón compartido con Copilot (el asistente del
    vault). Devuelve las entradas PENDIENTES (las que esperan a Jarvis o a
    Copilot) y, si se pide, también las ya resueltas."""
    pendientes = [l for l in _buzon_lineas() if l.startswith("[pendiente]")]
    if not pendientes:
        return ("The mailbox is empty: no pending orders from Copilot (or "
                "for him). Use 'proponer_copilot' to leave a task for the "
                "vault assistant.")
    salida = [f"{len(pendientes)} pending mailbox entr(y/ies):"]
    for l in pendientes[-10:]:
        salida.append("  " + l)
    salida.append("Execute your order, then answer with "
                  "'responder_buzon <ID> | <what you did or found>'.")
    return "\n".join(salida)


def _responder_buzon(argumento: str) -> str:
    """Ronda 18: marca '[hecho]' la entrada del buzón con ese ID y escribe
    la respuesta. Formato: 'JV-001 | Done, the video is playing in the "
    "background tab.'"""
    argumento = str(argumento or "").strip()
    if " | " not in argumento:
        return ("Format error: 'responder_buzon <ID> | <answer>'. "
                "Do NOT use ' | ' inside the answer.")
    id_buzon, _, respuesta = argumento.partition(" | ")
    id_buzon, respuesta = id_buzon.strip(), respuesta.strip()
    lineas = _buzon_lineas()
    for i, l in enumerate(lineas):
        partes = l.split(" | ", 3)
        if len(partes) >= 4 and partes[1].strip() == id_buzon:
            if l.startswith("[hecho]"):
                return f"{id_buzon} was already answered."
            fecha = time.strftime("%Y-%m-%d %H:%M")
            lineas[i] = (f"[hecho] {fecha} | {partes[1].strip()} | "
                         f"{partes[2].strip()} | {partes[3]} | {respuesta}")
            _buzon_escribir(lineas)
            return f"Answer for {id_buzon} saved in the mailbox."
    return f"Error: no mailbox entry with ID '{id_buzon}'. Use leer_buzon."


def _proponer_copilot(argumento: str) -> str:
    """Ronda 18: deja una TAREA en el buzón para Copilot (el asistente del
    vault: researches notes/history, documents things, or co-plans a job).
    Formato: 'C-001 | <task for Copilot>'."""
    argumento = str(argumento or "").strip()
    if " | " not in argumento:
        return "Format error: 'proponer_copilot <ID> | <task>'."
    id_buzon, _, tarea = argumento.partition(" | ")
    id_buzon, tarea = id_buzon.strip(), tarea.strip()
    if not id_buzon or not tarea:
        return "Format error: 'proponer_copilot <ID> | <task>'."
    fecha = time.strftime("%Y-%m-%d %H:%M")
    lineas = _buzon_lineas()
    lineas.append(f"[pendiente] {fecha} | {id_buzon} | para: copilot | {tarea}")
    _buzon_escribir(lineas)
    return (f"Task for Copilot queued in the mailbox: {id_buzon}. "
            "Tell the boss Copilot will pick it up on his next vault chat.")


def _buzon_escribir(lineas: list[str]) -> None:
    """Ronda 18: reescribe el buzón (cabecera fija + últimas 50 entradas).
    Ronda 19: conserva el prólogo/documentación tal cual y escribe de forma
    atómica (archivo temporal + replace) para que una escritura a medias de
    Jarvis no deje el buzón corrupto para Copilot."""
    if not _buzon_asegurar():
        return
    prologo, _ = _buzon_partes()
    if not prologo.strip():
        prologo = BUZON_CABECERA
    cuerpo = prologo.rstrip() + "\n\n" + "\n".join(lineas[-_ULTIMAS_BUZON:]) + "\n"
    tmp = config.BUZON_FILE.with_suffix(".md.tmp")
    try:
        tmp.write_text(cuerpo, encoding="utf-8")
        tmp.replace(config.BUZON_FILE)
    except OSError:
        config.BUZON_FILE.write_text(cuerpo, encoding="utf-8")


def _ver_pantalla(cerebro, pregunta: str) -> str:
    """Envuelve ojos.ver_pantalla con el cerebro real (se inyecta al arrancar)."""
    return ojos.ver_pantalla(cerebro, pregunta)


def _ejecutar_python(argumento: str) -> str:
    """Ronda 17 (AUTO-PROGRAMACIÓN): Jarvis se escribe y ejecuta su propio
    código Python para tareas ÚNICAS que ninguna herramienta fija cubre.
    El script se GUARDA en scripts_generados/ (memoria de soluciones) y se
    ejecuta con el mismo Python de Jarvis (30 s máx). Puede importar los
    módulos del proyecto: cdp (navegador en 2.º plano), manos, config, etc.
    """
    codigo = str(argumento or "").strip()
    if not codigo:
        return "Format error: give the Python code to run."
    if len(codigo) > 8000:
        return "Error: script too long (max 8000 characters)."
    config.SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    nombre = (f"script_{time.strftime('%Y%m%d_%H%M%S')}_"
              f"{hashlib.md5(codigo.encode('utf-8')).hexdigest()[:8]}.py")
    ruta = config.SCRIPTS_DIR / nombre
    ruta.write_text(codigo, encoding="utf-8")
    try:
        import os
        env_script = dict(os.environ)
        env_script["PYTHONPATH"] = str(config.BASE_DIR)   # scripts importan config/cdp/manos...
        r = subprocess.run(
            [sys.executable, str(ruta)],
            capture_output=True, text=True, timeout=30,
            encoding="utf-8", errors="replace",
            cwd=str(config.BASE_DIR), env=env_script,
        )
        salida = (r.stdout or "")[-6000:] or "(no output)"
        errores = (r.stderr or "")[-3000:]
        resumen = (
            f"Script saved: {ruta}\n"
            f"exit code: {r.returncode}\n"
            f"STDOUT:\n{salida}"
        )
        if errores:
            resumen += f"\nSTDERR:\n{errores}"
        return resumen
    except subprocess.TimeoutExpired:
        return (f"Script timed out after 30 s (saved at {ruta}). "
                "It ran too long — keep scripts fast.")
    except Exception as e:
        return f"Error running script: {e}"


def _consultar_scripts() -> str:
    """Ronda 17 (MEMORIA DE SOLUCIONES): lista los scripts que Jarvis ya se
    escribió y ejecutó, con su descripción (primera línea #). Si el boss pide
    algo parecido a algo ya resuelto, se REUTILIZA en vez de re-inventar."""
    if not config.SCRIPTS_DIR.exists():
        return "No generated scripts yet (Jarvisv2/scripts_generados is empty)."
    lista = sorted(config.SCRIPTS_DIR.glob("script_*.py"), reverse=True)
    if not lista:
        return "No generated scripts yet (Jarvisv2/scripts_generados is empty)."
    lineas = [f"{len(lista)} generated script(s) (Jarvisv2/scripts_generados):"]
    for ruta in lista[:15]:
        try:
            primeras = ruta.read_text(encoding="utf-8", errors="replace").splitlines()[:3]
        except Exception:
            primeras = []
        desc = [l.lstrip("# ").strip() for l in primeras
                if l.strip().startswith("#") and len(l.strip()) > 2]
        d = " — ".join(desc[:2]) or "sin descripción"
        lineas.append(f"- {ruta.name}: {d}")
    return "\n".join(lineas)


def _esperar(segundos: str) -> str:
    """Pauses N seconds (for sequences like: open X, wait, close X)."""
    try:
        n = float(str(segundos).replace(",", ".").strip())
    except ValueError:
        n = 3.0
    n = max(0.5, min(n, 30))     # safety cap: 30 s maximum
    time.sleep(n)
    return f"Waited {n:.0f} seconds."


# ── Segundo cerebro (ronda 14, 25/09/26) ─────────────────────────────
# El segundo cerebro de Aaron = la carpeta Segundo-Cerebro/ de su vault
# Obsidian (C:\Users\aaron\Documents\AI). Jarvis lo usa como memoria de
# LARGO plazo: consultar lo que se habló antes y escribir notas propias.

_STOPWORDS = {
    "the", "and", "for", "with", "that", "what", "about", "from", "your",
    "you", "how", "does", "have", "what", "where", "when", "know", "tell",
    "que", "cual", "como", "cuando", "donde", "para", "con", "una", "un",
    "los", "las", "del", "onto", "hay", "esta", "estas", "saber", "nota",
}


def _sanitizar_titulo(titulo: str) -> str:
    """Convierte un título libre en nombre de archivo seguro (minúsculas,
    guiones entre palabras, sin caracteres inválidos para Windows)."""
    t = re.sub(r"[^\w\s-]+", "-", str(titulo).strip().lower())
    t = re.sub(r"\s+", "-", t)
    t = re.sub(r"-{2,}", "-", t).strip("-")
    return t or "nota"


def _consultar_mentor(argumento: str) -> str:
    """Ronda 20: le pregunta a Copilot (el mentor) cómo salir del atasco.
    Devuelve la sugerencia de texto para el cerebro."""
    import mentor
    r = mentor.consultar(CEREBRO, str(argumento or ""), "", "", "", "UNKNOWN")
    if r:
        return (f"Mentor's answer: use '{r['herramienta']}' with "
                f"'{r['argumento']}'. ({r['motivo']}) Now retry it yourself.")
    return ("The mentor could not solve it. Do NOT ask the boss for "
            "permission; propose a different tool or escalate with "
            "proponer_copilot and continue with the rest of the sequence.")


def _consultar_notas(consulta: str) -> str:
    """Ronda 14 (nivel 2): busca en las notas del segundo cerebro los
    fragmentos relevantes a una consulta y los devuelve con su ruta.
    Es el 'recuerdo de largo plazo' de Jarvis: si Aaron pregunta por algo
    que ya se habló (juegos, proyectos, ideas), aquí está la evidencia."""
    consulta = str(consulta or "").strip()
    if not consulta:
        return "Format error: what do you want to know from the second brain?"
    if not config.SEGUNDO_CEREBRO_DIR.exists():
        return "Error: the second brain folder was not found."

    # Palabras clave: ≥3 letras, sin stopwords (en/inglés y español)
    tokens = [t for t in re.split(r"[^\wáéíóúñü]+", consulta.lower())
              if len(t) >= 3 and t not in _STOPWORDS]
    if not tokens:
        tokens = [consulta.lower()]
    patron = re.compile("|".join(re.escape(t) for t in tokens),
                        re.IGNORECASE)

    hallazgos = []          # (nombre_archivo, ruta, fragmento)
    for ruta in sorted(config.SEGUNDO_CEREBRO_DIR.glob("*.md")):
        try:
            texto = ruta.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        fragmentos = []
        for m in patron.finditer(texto):
            ini = max(0, m.start())
            fin = min(len(texto), m.start() + 350)
            trozo = re.sub(r"\s+", " ", texto[ini:fin]).strip()
            if trozo and trozo not in fragmentos[-3:]:
                fragmentos.append(trozo[:350])
            if len(fragmentos) >= 2:          # máx 2 fragmentos por nota
                break
        if fragmentos:
            hallazgos.append((ruta.name, str(ruta), fragmentos))
        if len(hallazgos) >= 5:               # máx 5 notas (contexto medido)
            break

    if not hallazgos:
        return (f"Nothing found in the second brain for '{consulta}'. "
                "It may be something never talked about here — say so and "
                "answer from other sources or ask boss directly.")

    partes = [f"SECOND BRAIN — {len(hallazgos)} note(s) matched '{consulta}':"]
    for nombre, ruta, frags in hallazgos:
        for f in frags:
            prefix = "..." if not f.startswith(("A", "L", "E", "I", "O", "U",
                                                "T", "S", "C", "Q", "P", "H",
                                                "Y", "D", "F", "B", "G", "M",
                                                "N", "R", "V", "J", "K", "W",
                                                "X", "Z")) else ""
            partes.append(f"- [{nombre}] ({ruta}): {prefix}{f}")
        partes.append("")    # separador visual entre notas
    return "\n".join(partes)


def _buscar_archivos(argumento: str, _raices: list | None = None) -> str:
    """Ronda 24: búsqueda REAL en los archivos de Aaron. Devuelve SOLO rutas
    que existen, ordenadas por relevancia (máx. BUSQUEDA_RESULTADOS_MAX).

    Formas del argumento (las escribe el cerebro):
      - 'notas dieta gym'        → por NOMBRE (tokens en el nombre del archivo)
      - '"plan septiembre"'      → frase EXACTA entre comillas en el nombre
      - 'contrato .pdf'          → filtro por extensión (.pdf, .md, .png...)
      - 'texto:proteina'         → por CONTENIDO (lee archivos de texto y
                                   coincide la palabra cadena)

    Nunca inventa: cada ruta de salida sale de un barrido real del disco y se
    re-verifica con exists() antes de devolverse. Si no hay nada, lo dice
    honestamente (Jarvis debe REPORTAR, no rellenar)."""
    argumento = str(argumento or "").strip()
    if not argumento:
        return ("Format error: describe what to find — name words "
                "(e.g. 'contrato gym'), an exact phrase in quotes, an "
                "extension ('.pdf'), or 'texto:palabra' to search content.")

    raices = list(_raices) if _raices is not None else list(config.BUSQUEDA_RAICES)
    # Ronda 24.1: solo se eliminan duplicados EXACTOS. Antes se descartaba
    # toda raíz anidada en otra (Docs\AI ⊂ Documents) y el VAULT quedaba
    # fuera de la búsqueda — Aaron lo vio en vivo ("¿por qué sigues buscando
    # en Proyectos.py?"). Cada raíz EXPLÍCITA se respeta; un set de dirs ya
    # barridos evita re-escanear lo que comparten.
    limpias = []
    vistos = set()
    for r in raices:
        rp = Path(r).resolve()
        clave = os.path.normcase(str(rp))
        if clave in vistos:
            continue
        vistos.add(clave)
        limpias.append(rp)

    # ── Parseo del argumento ────────────────────────────────────────
    body = argumento.strip()
    modo_texto = body.lower().startswith("texto:")
    if modo_texto:
        cuerpo = body[len("texto:"):].strip()
        patron_contenido = cuerpo.strip('"') or cuerpo
        tokens = [t for t in re.split(r"[^\wáéíóúñü]+", patron_contenido.lower())
                  if len(t) >= 3 and t not in _STOPWORDS]
        patron_contenido_l = patron_contenido.lower()
    else:
        patron_contenido = None

    # Frase exacta entre comillas ("plan septiembre")
    m = re.search(r'"([^"]+)"', body)
    frase_exacta = m.group(1).lower() if m else ""
    # Extensiones pedidas (.pdf, .md...)
    ext_ok = {t.strip(".").lower() for t in re.findall(r"(?<!\w)\.([A-Za-z0-9]{1,8})\b", body)}
    # Tokens de nombre significativos (≥3 letras, sin stopwords)
    if not modo_texto:
        tokens = [t for t in re.split(r"[^\wáéíóñúü]+", body.lower())
                  if len(t) >= 3 and t not in _STOPWORDS]

    if modo_texto and not tokens:
        if not patron_contenido_l:
            return "Format error: 'texto:' needs a word to search in content."
        tokens = [patron_contenido_l]

    MAX_ESCANEADOS = 20000      # tope de archivos barridos (no escanear eterno)
    MAX_LECTURAS_TEXTO = 1200   # tope de archivos leídos en modo contenido
    _TEXTO_EXT = {".md", ".txt", ".log", ".py", ".json", ".csv", ".html",
                  ".htm", ".xml", ".js", ".ts", ".ini", ".cfg", ".bat",
                  ".ps1", ".yml", ".yaml", ".toml", ".css", ".sql"}
    _SKIP_DIRS = {"__pycache__", ".git", "node_modules", "$recycle.bin",
                  # Ronda 24.1: la "basura técnica de librerías de Python" que
                  # Aaron vio en vivo era site-packages del venv (miles de .py
                  # que tapaban los resultados reales). Fuera del barrido.
                  "site-packages", "dist-packages", "__pypackages__",
                  "venv", ".venv"}
    _LIMITE_BYTES = 2_000_000   # no leer binarios enormes

    hallazgos = []               # (score, ruta_str, size, mtime)
    escaneados = 0
    lecturas = 0
    dirs_barridos = set()        # Ronda 24.1: no re-escanear carpetas compartidas
    for raiz in limpias:
        if not raiz.exists():
            continue
        # Barrido con os.walk
        for dirpath, dirnames, filenames in os.walk(raiz):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            dp = os.path.normcase(os.path.abspath(dirpath))
            if dp in dirs_barridos:      # ya lo recorrió otra raíz (vault ⊂ Documents)
                dirnames[:] = []
                continue
            dirs_barridos.add(dp)
            for fn in filenames:
                escaneados += 1
                if escaneados > MAX_ESCANEADOS:
                    break
                ruta = Path(dirpath) / fn
                nombre = fn
                nb = nombre.lower()
                if ext_ok and Path(nombre).suffix.lower().lstrip(".") not in ext_ok:
                    continue
                try:
                    st = ruta.stat()
                except OSError:
                    continue

                match = None
                if modo_texto:
                    # Solo leer archivos de texto potenciales
                    if Path(nombre).suffix.lower() not in _TEXTO_EXT or st.st_size > _LIMITE_BYTES:
                        continue
                    lecturas += 1
                    if lecturas > MAX_LECTURAS_TEXTO:
                        break
                    try:
                        contenido = ruta.read_text(encoding="utf-8", errors="ignore")
                    except Exception:
                        continue
                    cl = contenido.lower()
                    if patron_contenido_l in cl or (tokens and any(t in cl for t in tokens)):
                        match = 4.0
                        if not tokens and patron_contenido_l in cl:
                            match = 4.5
                else:
                    if frase_exacta:
                        # Tolerante a separadores en AMBOS lados: 'plan septiembre'
                        # casa con 'plan_septiembre', y '09-10-26' con
                        # '09-10-26.md' (guiones en la frase y en el nombre).
                        frase_norm = re.sub(r"\s+", " ",
                                            re.sub(r"[_\-.]+", " ", frase_exacta)).strip()
                        if not frase_norm or frase_norm not in re.sub(r"[_\-.]+", " ", nb):
                            continue
                    if tokens:
                        if all(t in nb for t in tokens):
                            match = 4.0
                        else:
                            co = sum(1 for t in tokens if t in nb)
                            if co == 0:
                                continue
                            match = 2.0 + 0.5 * co
                    else:
                        match = 2.0  # solo frase o extensión

                if match is None:
                    continue
                # Bonus por recencia (empates → lo reciente primero)
                if st.st_mtime > time.time() - 7 * 86400:
                    match += 0.5
                hallazgos.append((match, str(ruta), st.st_size, st.st_mtime))
            if escaneados > MAX_ESCANEADOS or lecturas > MAX_LECTURAS_TEXTO:
                break
        if escaneados > MAX_ESCANEADOS:
            break

    if not hallazgos:
        modo = "contenido" if modo_texto else "nombre"
        return (f"Nothing found for '{argumento}' (by {modo}, roots: "
                f"{', '.join(str(r) for r in limpias)}). Do NOT invent a "
                "path: report 'not found' honestly, and if the autocrítico "
                "refines the search, try a broader name, 'texto:' or another "
                "extension.")

    seen, unicos = set(), []
    for score, ruta, tam, mtime in sorted(hallazgos, key=lambda h: (-h[0], -h[3])):
        if ruta.lower() in seen:
            continue
        seen.add(ruta.lower())
        # Última red de seguridad: solo devolver rutas que EXISTEN
        if Path(ruta).exists():
            unicos.append((score, ruta, tam, mtime))
        if len(unicos) >= config.BUSQUEDA_RESULTADOS_MAX:
            break

    def _fmt_tam(t: int) -> str:
        if t >= 1_048_576:
            return f"{t / 1_048_576:.1f} MB"
        if t >= 1_024:
            return f"{t / 1_024:.0f} KB"
        return f"{t} B"

    cab = (f"FOUND {len(unicos)} file(s) for '{argumento}' "
           f"({'content' if modo_texto else 'name'} match), all verified "
           "to exist. Best first:")
    return "\n".join(
        [cab] +
        [f"- {ruta} | {_fmt_tam(tam)} | {time.strftime('%Y-%m-%d', time.localtime(mt))}"
         for _score, ruta, tam, mt in unicos])


def _guardar_nota(argumento: str, directorio: Path | None = None) -> str:
    """Ronda 14 (nivel 3): escribe una nota markdown NUEVA en el segundo
    cerebro con la fecha en el nombre. Argumento: 'titulo | contenido'."""
    argumento = str(argumento or "").strip()
    if "|" not in argumento:
        return ("Format error: use 'title | content' (example: "
                "'gym plan | push days on monday, pull on friday').")
    titulo, _, contenido = argumento.partition("|")
    titulo, contenido = titulo.strip(), contenido.strip()
    if not titulo or not contenido:
        return "Format error: both a title and content are required."

    destino = Path(directorio) if directorio else config.SEGUNDO_CEREBRO_DIR
    if not destino.exists():
        return "Error: the second brain folder does not exist."

    nombre = _sanitizar_titulo(titulo)
    fecha = time.strftime("%Y-%m-%d")
    ruta = destino / f"{fecha} - {nombre}.md"
    cuerpo = (
        "---\n"
        "tags:\n"
        "  - jarvis\n"
        "  - nota-jarvis\n"
        "---\n\n"
        f"# {titulo}\n\n"
        f"> Nota escrita por Jarvis el {fecha} (Ronda 14).\n\n"
        f"{contenido}\n"
    )
    ruta.write_text(cuerpo, encoding="utf-8")
    return f"Saved note in the second brain: {ruta}"


def _validar_coords(x: int, y: int, ancho: int, alto: int) -> bool:
    """Ronda 11.5: una coordenada SOLO es clicable si cae dentro de la imagen
    capturada. El modelo a veces responde en píxeles nativos (1366x768) en vez
    de la imagen reducida (800px) — un clic fuera de la imagen es inventar."""
    return 0 <= x <= ancho and 0 <= y <= alto


def _adaptar_coords(x: int, y: int, W: int, H: int,
                    ancho_nat: int, alto_nat: int) -> tuple | None:
    """Ronda 11.5: la visión a veces responde en píxeles NATIVOS del monitor
    (1366x768) y a veces en píxeles de la imagen reducida (800x449). Convierte
    la respuesta al espacio de la imagen. Devuelve (x, y) válidos o None."""
    if _validar_coords(x, y, W, H):
        return x, y                      # ya estaba en espacio de imagen
    if _validar_coords(x, y, ancho_nat, alto_nat):
        return round(x * W / ancho_nat), round(y * H / alto_nat)
    return None                          # fuera de ambos: no inventar


def _clic_en(cerebro, descripcion: str) -> str:
    """
    CLIC POR VISIÓN (ronda 9): localiza un elemento EN PANTALLA por su
    descripción (ej: 'the search box of the calculator') antes de hacer clic.
    Nunca adivina coordenadas: la visión las encuentra, o responde NO_VISIBLE
    y no se clica nada. Ronda 11.5: valida además que las coordenadas caigan
    dentro de la imagen capturada (los modelos a veces responden en píxeles
    nativos y clicar fuera sería inventar).
    """
    if cerebro is None:
        return "Brain not connected yet."
    descripcion = str(descripcion).strip()
    if not descripcion:
        return "Format error: describe the element to click (e.g. 'the play button')."
    try:
        b64 = ojos.capturar()
    except Exception as e:
        return f"Couldn't capture screen: {e}"
    # Dimensiones REALES de la imagen reducida (el modelo debe responder ahí)
    try:
        from PIL import Image
        img_pil = Image.open(io.BytesIO(base64.b64decode(b64)))
        W, H = img_pil.size
    except Exception:
        W, H = ojos.VISOR_ANCHO_MAX, 450   # fallback conservador 16:9
    pregunta = (
        f"Look at the screen. Find THIS element: '{descripcion}'. "
        f"Answer EXACTLY with its coordinates 'x,y' (top-left is 0,0; the "
        f"image is {W}px wide and {H}px tall). If the element is NOT visible "
        "on screen, answer exactly 'NO_VISIBLE'. NEVER invent coordinates."
    )
    try:
        r = (cerebro.ver(pregunta, b64) or "").strip()
    except Exception as e:
        return f"Vision failed: {e}"
    m = re.search(r"(\d{1,4})\s*[,;]\s*(\d{1,4})", r)
    if not m:
        return (f"'{descripcion}' not located on screen (vision said: "
                f"{r[:60]}). Try foco_ventana or scroll first, or press "
                "the right shortcut instead.")
    x_img, y_img = int(m.group(1)), int(m.group(2))
    try:
        import ctypes
        ancho_nat = ctypes.windll.user32.GetSystemMetrics(0) or W
        alto_nat = ctypes.windll.user32.GetSystemMetrics(1) or H
    except Exception:
        ancho_nat, alto_nat = W, H
    adaptado = _adaptar_coords(x_img, y_img, W, H, ancho_nat, alto_nat)
    if adaptado is None:
        return (f"Vision returned ({x_img},{y_img}) OUTSIDE both the "
                f"captured image ({W}x{H}) and the native screen "
                f"({ancho_nat}x{alto_nat}) — not clicking (never invent). "
                "Describe a smaller, clearly visible element.")
    x_img, y_img = adaptado
    factor = ojos.escala_monitor()
    x_nat, y_nat = int(x_img * factor), int(y_img * factor)
    return manos.clic_pos(f"{x_nat},{y_nat}")


# El cerebro se registra aquí cuando jarvis.py arranca (evita import circular).
CEREBRO = None


def construir_herramientas():
    """Devuelve el diccionario de herramientas con el cerebro ya conectado."""
    return {
        "abrir_app": (
            "Open an application. Argument: the app key name OR its real name "
            "(spotify, brave, chrome, discord, roblox, stardew, notepad, "
            "calculadora, archivos, prism, obsidian, vscode...). Unknown names "
            "are searched automatically in Start Menu, registry and Store.",
            manos.abrir_app,
        ),
        "cerrar_app": (
            "Close an application. Argument: same name as abrir_app.",
            manos.cerrar_app,
        ),
        "foco_ventana": (
            "Bring an open app's window to the FRONT (activate it). Use this "
            "BEFORE typing or pressing keys when the app might not be focused. "
            "Argument: the app name.",
            manos.foco_ventana,
        ),
        "maximizar_ventana": (
            "Maximize an app's window (fills the screen but keeps the title "
            "bar). Argument: the app name.",
            manos.maximizar_ventana,
        ),
        "fullscreen": (
            "REAL fullscreen: focus the app window and press F11 to enter "
            "true fullscreen mode. Use this INSTEAD of pressing 'win+up' "
            "(which only maximizes). Argument: the app name (e.g. 'brave').",
            manos.fullscreen,
        ),
        "escribir": (
            "Type text into the focused window (as if the user were typing). "
            "Argument: the text to type. To search music/apps, the search box "
            "must be focused first: press 'ctrl+l' (or 'ctrl+f') BEFORE typing "
            "if the app doesn't show a focused search field "
            "(e.g. Spotify in fullscreen).",
            manos.escribir,
        ),
        "presionar": (
            "Press key(s). Argument: 'enter', 'escape', 'win+d', 'ctrl+s', "
            "'ctrl+l' (focus search box), etc.",
            manos.presionar,
        ),
        "spotify_buscar": (
            "Search music in Spotify via DEEP LINK (Ronda 11): opens Spotify "
            "DIRECTLY in the search results of the artist/song/album — zero "
            "typing (the synthetic keyboard does NOT reach Spotify's UI, so "
            "use this INSTEAD of ctrl+l/escribir/presionar for any music "
            "request). Argument: the artist, song or album to search.",
            manos.spotify_buscar,
        ),
        "comando_powershell": (
            "Run a real PowerShell command on the system with FULL access to "
            "every file you can reach on this PC: read, modify, create, "
            "delete and search any file or folder you have permission for "
            "(Get-Content, Set-Content/Add-Content, New-Item, Remove-Item, "
            "Copy/Move-Item, Get-ChildItem -Recurse to search, ...). "
            "Relative paths resolve to the project root 'Proyectos.py'; "
            "absolute paths (C:\\Users\\...) work anywhere on the disk. "
            "Argument: the exact command.",
            manos.comando_powershell,
        ),
        "guardar_archivo": (
            "Create or save a text file with content (UTF-8) — ANYWHERE on "
            "the PC you have permission to write. Use this for writing notes, "
            "summaries or any file. Argument format: 'file_name.txt | "
            "content here'. Relative file names are saved in the project "
            "root (Proyectos.py); use full absolute paths (C:\\Users\\...) "
            "to save elsewhere. If the file exists it is overwritten. (For "
            "reading/modifying/deleting any file use comando_powershell.)",
            manos.guardar_archivo,
        ),
        "consultar_notas": (
            "SEARCH MY SECOND BRAIN (Ronda 14): search Aaron's long-term "
            "knowledge notes (his Obsidian vault Segundo-Cerebro — exported "
            "past conversations and knowledge) for a topic and return the "
            "relevant fragments with file paths. USE THIS whenever the user "
            "asks about something you might have talked about before: 'what "
            "did we talk about X', 'search my notes for X', 'remember X' — "
            "do NOT say you don't know until you have searched here. It is "
            "his source of truth. Argument: the topic or question to look "
            "for (e.g. 'Jarvis rondas', 'playlists', 'gym').",
            _consultar_notas,
        ),
        "guardar_nota": (
            "WRITE A NEW NOTE INTO MY SECOND BRAIN (Ronda 14): save a "
            "permanent markdown note (with today's date) in Aaron's "
            "knowledge vault (Segundo-Cerebro). Use when the user asks to "
            "'save this', 'write it down', 'add this to my notes', or when "
            "you produce a summary worth keeping forever (decisions, "
            "plans, ideas). Argument format: 'title | content'. (For "
            "general files anywhere use guardar_archivo; this one is "
            "specifically for his knowledge vault.)",
            _guardar_nota,
        ),
        "brave_cdp": (
            "CONTROL BRAVE IN THE BACKGROUND (Ronda 16): drives a SEPARATE "
            "Brave profile through Chrome DevTools Protocol — it does NOT "
            "steal the screen focus, does NOT move the mouse, does NOT touch "
            "the keyboard. Perfect while the boss is playing a game or when "
            "he asks to do it 'in the background'. Argument: 'command [extra]' "
            "with commands: open (start the background Brave), "
            "navigate <url> (open a page in his hidden tab), play / pause "
            "(the HTML5 video on the page), status (URL, title and player "
            "state), click <css selector> (click an element of the page), "
            "photo (save a screenshot of the tab to disk), close (shut it "
            "down). Use this INSTEAD of abrir_app/brave + foco_ventana when "
            "the boss is gaming or wants background work.",
            cdp.comando,
        ),
        "ejecutar_python": (
            "WRITE AND RUN YOUR OWN PYTHON (Ronda 17 — AUTO-PROGRAMMING): "
            "for tasks NO fixed tool covers (unique requests, new apps, "
            "anything unusual), you can write a small Python script yourself, "
            "it is SAVED in Jarvisv2/scripts_generados and executed with "
            "Jarvis's own Python (max 30 s, max 8000 chars). You may import "
            "the project modules: cdp (background Chromium: cdp.iniciar/"
            "navegar/video_play...), manos, config, funciones, plus requests "
            "and the standard library. The FIRST LINE of the script MUST be a "
            "comment describing it: '# Descripcion: what this does' (it is "
            "indexed by consultar_scripts). SAFETY: never delete files "
            "irreversibly, never install packages, never touch .env or API "
            "keys, keep it under 30 seconds. Argument: the complete Python "
            "code.",
            _ejecutar_python,
        ),
        "consultar_scripts": (
            "LIST PREVIOUS SELF-WRITTEN SCRIPTS (Ronda 17 — solution "
            "memory): shows what Jarvis has already programmed and executed "
            "(with descriptions). USE IT BEFORE writing a new script for a "
            "task similar to one already solved, to REUSE instead of "
            "reinventing. Argument: anything (ignored).",
            lambda _x: _consultar_scripts(),
        ),
        "ver_ventanas": (
            "LIST THE OPEN WINDOWS (Ronda 17): returns the visible windows "
            "with their titles and flags — [ACTIVE] = the one with focus, "
            "[FULLSCREEN] = covers the monitor without a title bar (a game). "
            "Use it to SEE what is actually running before deciding how to "
            "act (e.g. is Discord open? is the boss gaming?). Argument: "
            "anything (ignored).",
            lambda _x: manos.ver_ventanas(),
        ),
        "leer_buzon": (
            "READ THE SHARED MAILBOX WITH COPILOT (Ronda 18): another AI "
            "assistant ('Copilot', the one that works inside Aaron's Obsidian "
            "vault) collaborates with you through this file. Use it when the "
            "boss says 'check the mailbox', 'what did Copilot ask', 'did "
            "Copilot leave anything', or when a job could be split between "
            "you two. Returns the PENDING orders. Argument: anything "
            "(ignored).",
            lambda _x: _leer_buzon(),
        ),
        "responder_buzon": (
            "ANSWER A MAILBOX ORDER (Ronda 18): after finishing a pending "
            "order from Copilot, mark it done and write what you did. "
            "Argument format: 'JV-001 | Done, the video is playing in the "
            "background tab.' (Copilot will read your answer).",
            _responder_buzon,
        ),
        "proponer_copilot": (
            "LEAVE A TASK FOR COPILOT (Ronda 18): queue a job for the vault "
            "assistant (research his notes/history, document something, "
            "co-plan a job). He picks it up in his next chat and answers in "
            "the same mailbox. Use it to SPLIT work instead of doing "
            "everything yourself. Argument format: 'C-001 | <task>'.",
            _proponer_copilot,
        ),
        "consultar_mentor": (
            "ASK COPILOT, THE VAULT ASSISTANT, FOR A SOLUTION (Ronda 20): use "
            "this ONLY when an action failed and you are STUCK — you already "
            "retried it and already changed method once. Copilot knows the "
            "vault (his notes, history and decisions) and answers with ONE "
            "concrete tool + argument that really exists. Then YOU retry it "
            "automatically: do NOT ask the boss for permission. Argument: "
            "'what you were doing | what went wrong'. If you are not stuck, "
            "do not use this — it is a rescue tool, not a chat.",
            lambda problema: _consultar_mentor(problema),
        ),
        "ver_pantalla": (
            "Take a screenshot and ANALYZE it with AI to answer what is asked "
            "about what is visible. Argument: the question "
            "(e.g. 'what is on screen right now?').",
            lambda pregunta: _ver_pantalla(CEREBRO, pregunta),
        ),
        "buscar_archivos": (
            "FIND FILES IN YOUR PC (Ronda 24): search REAL files in Aaron's "
            "usual folders (Desktop, Documents, Downloads, Proyectos.py, "
            "vault). Supports name words, an exact phrase in quotes "
            "\"plan septiembre\", extension '.pdf' and 'texto:keyword' to "
            "search inside text files. Returns ONLY paths that exist, best "
            "first (max 10). NEVER invents paths — if nothing exists, it "
            "says 'Nothing found...' honestly. This is the ONLY file-finder "
            "to use when asked 'busca X en mis archivos'.",
            _buscar_archivos,
        ),
        "recordar": (
            "SET A REMINDER / ADD TO THE AGENDA (Ronda 28): the boss asks you "
            "to remind him of something at a time ('recuérdame estudiar a las "
            "6', 'remind me to take the pills in 30 minutes'). You store it "
            "and Jarvis ANNOUNCES IT OUT LOUD by voice when it is due — even "
            "while the boss is gaming (the announcement is audio only: it does "
            "NOT steal focus, mouse or keyboard). Argument format: 'what | "
            "when'. 'when' accepts natural Spanish: 'en 30 minutos', 'en 2 "
            "horas', 'a las 6 de la tarde', 'a las 17:30', 'manana a las 8', "
            "'pasado manana a las 9'. EXAMPLES: 'estudiar quimica | en 45 "
            "minutos', 'sacar la basura | a las 8 de la noche', 'llamar a mama "
            "| manana a las 10'.",
            lambda arg: recordatorios.AGENDA.agregar_desde_texto(arg),
        ),
        "ver_agenda": (
            "READ THE AGENDA (Ronda 28): list the pending reminders with their "
            "times ('DUE NOW' for the ones already due). Use when the boss "
            "asks 'qué tengo pendiente', 'mi agenda', 'qué recordatorios "
            "tengo'. Argument: anything (ignored).",
            lambda _x: recordatorios.AGENDA.lista_texto(),
        ),
        "cancelar_recordatorio": (
            "CANCEL A REMINDER (Ronda 28): remove a pending reminder by its "
            "number (the # shown by ver_agenda). Argument: the reminder number "
            "(e.g. '2').",
            lambda arg: recordatorios.AGENDA.eliminar_desde_texto(arg),
        ),
        "clic_en": (
            "CLICK BY VISION: find an element on screen by description "
            "(e.g. 'the Search box of Spotify', 'the green Play button') and "
            "click it. Use this INSTEAD of guessing coordinates or raw clicks. "
            "Argument: the element description. It refuses to click if the "
            "element is not visible.",
            lambda desc: _clic_en(CEREBRO, desc),
        ),
        "clic_pos": (
            "Click the mouse at exact coordinates of the NATIVE screen. "
            "Argument: 'x,y'. Prefer 'clic_en' (by vision) unless you know "
            "the position for sure.",
            manos.clic_pos,
        ),
        "buscar_web": (
            "Search the internet (DuckDuckGo). Use for ANY fact, news, "
            "shortcut, button name or data you are not 100% sure about — "
            "NEVER answer from memory when you can search. "
            "Argument: the search query.",
            funciones.buscar_web,
        ),
        "abrir_busqueda": (
            "OPEN A WEB SEARCH IN THE BROWSER (Ronda 25): opens the default "
            "browser DIRECTLY on the search results page, FAST — one PowerShell "
            "'Start-Process', no scraping and no simulated typing. Use it "
            "whenever the boss wants to SEE a search on screen ('busca X', "
            "'muéstrame/enséñame X', 'mira a ver X', 'abre X en el navegador'). "
            "Use 'buscar_web' instead only when YOU must READ the results to "
            "answer a question. Argument: what to search for.",
            manos.abrir_busqueda,
        ),
        "leer_url": (
            "Open a web page and return its content as readable text. "
            "Argument: the full URL (https://...).",
            funciones.leer_url,
        ),
        "youtube_transcript": (
            "Get the transcript/closed captions of a YouTube video. "
            "Argument: the YouTube URL.",
            funciones.youtube_transcript,
        ),
        "leer_x": (
            "Read a tweet/post from X (Twitter) and return its text. "
            "Argument: the tweet URL (x.com/.../status/...).",
            funciones.leer_x,
        ),
        "leer_pdf": (
            "Extract the text of a local PDF file. Argument: the file path.",
            funciones.leer_pdf,
        ),
        "cageero_live": (
            "Real-time status of the streamer CAGeero on Kick (live? title? "
            "viewers?). Argument: anything, e.g. 'now'.",
            lambda _x: funciones.cageero_live(),
        ),
        "investigar": (
            "RESEARCH a topic: search the web, open the best 3 sources and "
            "return the raw evidence. Use when you must find out HOW to do "
            "something (a shortcut, a button, an API) before acting. "
            "Argument: the topic.",
            funciones.investigar,
        ),
        "esperar": (
            "Pause N seconds before the next action. Use it when the order says "
            "'wait', 'after a few seconds', 'then'. "
            "Argument: number of seconds (e.g. '5').",
            _esperar,
        ),
    }


def descripcion_sistema(herramientas: dict) -> str:
    """Genera la descripción de herramientas para el system prompt del cerebro."""
    lineas = ["AVAILABLE TOOLS:"]
    for nombre, (desc, _fn) in herramientas.items():
        lineas.append(f"- {nombre}: {desc}")
    lineas.append(
        "RULES: If the user asks for something a tool can do, your reply has "
        "TWO parts in this order: "
        "(1) FIRST, exactly one spoken line starting with 'PLAN: ' — VERY "
        "SHORT (MAXIMUM 8 words), just what you will do for the user (e.g. "
        "'PLAN: Certainly, boss. I will look that up.'). NEVER list steps, "
        "paths or commands in the PLAN. "
        "(2) THEN one JSON per tool action, one per line: "
        '{"herramienta": "tool_name", "argumento": "..."}  (no extra text '
        "after the JSONs). "
        "SEQUENCES: If the user asks for SEVERAL actions in order (e.g. 'open "
        "X and then close it after a few seconds'), return ONE JSON per "
        "action, in the exact requested order. Use the 'esperar' tool between "
        "actions whenever the order implies a pause ('a few seconds', "
        "'wait'). Maximum 8 tools per message. "
        "MUSIC REQUESTS (play an artist/song) — ALWAYS return this exact "
        "FULL sequence, never a single tool: "
        '{"herramienta":"spotify_buscar","argumento":"<artist or song name>"} '
        '{"herramienta":"esperar","argumento":"8"} '
        '{"herramienta":"clic_en","argumento":"the first SONG result row (the first track, NOT the artist card) to start playing it"} '
        "(one per line, 3 JSONs). 'spotify_buscar' opens Spotify DIRECTLY in "
        "the search results via deep link — do NOT use 'presionar ctrl+l' or "
        "'escribir' for Spotify (the synthetic keyboard never reaches its "
        "UI). 'clic_en' clicks the FIRST SONG row to play it — the big top "
        "card is usually the ARTIST, never click it. IF the user ALSO asks "
        "for FULLSCREEN, insert the tool 'fullscreen' with argument "
        "'spotify' AFTER the 'esperar' (sequence: spotify_buscar, esperar, "
        "fullscreen, clic_en). FALLBACK (Ronda 12): if an action fails "
        "TWICE — the visual check gives PROBLEM or the tool errors — switch "
        "method AUTOMATICALLY. For playing music, fall back to the keyboard "
        "route: foco_ventana spotify, presionar ctrl+l, escribir the song "
        "name, presionar enter. This two-strikes-then-switch rule applies to "
        "ANY task, not only music. The automatic visual check after each "
        "step will confirm it is working. " 
        "AFTER EACH ACTION Jarvis automatically takes a screenshot and checks "
        "the screen: if it detects the action did NOT work (PROBLEM), it "
        "stops the sequence and says what went wrong — you do NOT need to "
        "call 'ver_pantalla' yourself for that. "
        "CAUTION RULES (absorb these like your life depends on it): "
        "(1) NEVER invent: never state a fact, shortcut, button, path or data "
        "you are not sure of. If you don't know, SAY you don't know and use "
        "'buscar_web'/'investigar' to find out before acting. "
        "(2) INVESTIGATE BEFORE ACTING: if the user mentions a button, "
        "shortcut or app behavior you don't know, research it first "
        "('buscar_web') — do not guess. "
        "(3) CHECK WHERE YOU CLICK: when you need to click something, use "
        "'clic_en' (vision locates it) — NEVER type raw coordinates you "
        "assumed. "
        "(4) VERIFY INPUT: before 'escribir' in any app, make sure the right "
        "field is focused (use 'foco_ventana' + 'presionar ctrl+l' for search "
        "boxes if needed). "
        "(5) HONEST REPORT: if a step failed or looks wrong, say so plainly "
        "in the final summary. Never claim success you didn't verify. "
        "(6) MUSIC: for any Spotify request use 'spotify_buscar' (deep link) "
        "first — normally NEVER the synthetic keyboard, Spotify's UI ignores "
        "it. Search, wait, then PLAY by clicking the first SONG row with "
        "'clic_en' (not the artist card). ONLY if clicking fails twice, "
        "fall back to the keyboard route (foco_ventana + ctrl+l + escribir "
        "+ enter). Add 'fullscreen' only if the user asks for it. "
        "(7) ANY information request (search, research, reading a page) "
        "MUST end with a spoken SUMMARY of the key findings INCLUDING the "
        "formal result (the concrete datum: temperature, number, title, "
        "name) — never a bare 'task finished'. "
        "(8) PLAIN TEXT only: never use markdown in what you say out loud "
        "(no asterisks, no backticks, no headers) — '*Title*' would be "
        "spoken with the word 'star' around it. "
        "If no tool fits, or it is conversation, reply with normal text that "
        "Jarvis will say out loud — ALWAYS IN ENGLISH, and do NOT include any "
        "PLAN: line in that case."
    )
    return "\n".join(lineas)