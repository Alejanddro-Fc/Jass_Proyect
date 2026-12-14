# Tools/archivos.py — Segundo cerebro + búsqueda real de archivos (Rondas
# 14/24; extraído de tools.py en la Ronda 34).
#
# Regla de oro: NUNCA inventar. Las notas salen de SEGUNDO_CEREBRO_DIR y las
# rutas de búsqueda solo se devuelven si existen de verdad en el disco.

import os
import re
import time
from pathlib import Path

import config

# Palabras vacías (español e inglés) que no aportan a una búsqueda.
_STOPWORDS = {
    "the", "and", "for", "with", "that", "what", "about", "from", "your",
    "you", "how", "does", "have", "what", "where", "when", "know", "tell",
    "que", "cual", "como", "cuando", "donde", "para", "con", "una", "un",
    "los", "las", "del", "onto", "hay", "esta", "estas", "saber", "nota",
}

# Topes del barrido (antes vivían dentro de la función; ahora son constantes
# del módulo para poder probarlos y ajustarlos sin tocar la lógica).
MAX_ESCANEADOS = 20000      # tope de archivos barridos (no escanear eterno)
MAX_LECTURAS_TEXTO = 1200   # tope de archivos leídos en modo contenido
LIMITE_BYTES = 2_000_000    # no leer binarios enormes
TEXTO_EXT = {".md", ".txt", ".log", ".py", ".json", ".csv", ".html",
             ".htm", ".xml", ".js", ".ts", ".ini", ".cfg", ".bat",
             ".ps1", ".yml", ".yaml", ".toml", ".css", ".sql"}
SKIP_DIRS = {"__pycache__", ".git", "node_modules", "$recycle.bin",
             # Ronda 24.1: la "basura técnica de librerías de Python" que
             # Aaron vio en vivo era site-packages del venv (miles de .py
             # que tapaban los resultados reales). Fuera del barrido.
             "site-packages", "dist-packages", "__pypackages__",
             "venv", ".venv"}


def sanitizar_titulo(titulo: str) -> str:
    """Convierte un título libre en nombre de archivo seguro (minúsculas,
    guiones entre palabras, sin caracteres inválidos para Windows)."""
    t = re.sub(r"[^\w\s-]+", "-", str(titulo).strip().lower())
    t = re.sub(r"\s+", "-", t)
    t = re.sub(r"-{2,}", "-", t).strip("-")
    return t or "nota"


def consultar_notas(consulta: str) -> str:
    """Ronda 14 (nivel 2): busca en las notas del segundo cerebro los
    fragmentos relevantes a una consulta y los devuelve con su ruta.
    Es el 'recuerdo de largo plazo' de Jass: si Aaron pregunta por algo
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

    hallazgos = []          # (nombre_archivo, ruta, texto_completo, fragmentos)
    for ruta in sorted(config.SEGUNDO_CEREBRO_DIR.glob("*.md")):
        try:
            texto = ruta.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        fragmentos = []     # (posición_ini, texto)
        for m in patron.finditer(texto):
            ini = max(0, m.start())
            fin = min(len(texto), m.start() + 350)
            trozo = re.sub(r"\s+", " ", texto[ini:fin]).strip()
            if trozo and all(trozo != f for _, f in fragmentos[-3:]):
                fragmentos.append((ini, trozo[:350]))
            if len(fragmentos) >= 2:          # máx 2 fragmentos por nota
                break
        if fragmentos:
            hallazgos.append((ruta.name, str(ruta), texto, fragmentos))
        if len(hallazgos) >= 5:               # máx 5 notas (contexto medido)
            break

    if not hallazgos:
        return (f"Nothing found in the second brain for '{consulta}'. "
                "It may be something never talked about here — say so and "
                "answer from other sources or ask boss directly.")

    partes = [f"SECOND BRAIN — {len(hallazgos)} note(s) matched '{consulta}':"]
    for nombre, ruta, texto, frags in hallazgos:
        for ini, f in frags:
            # Ronda 34: el "..." indica que el fragmento empieza A MITAD de
            # una línea, no que empiece en mayúscula (antes se comprobaba una
            # lista de mayúsculas: un trozo que empezaba en minúscula o con
            # un número siempre llevaba "..." aunque fuera el inicio exacto).
            linea_ini = texto.rfind("\n", 0, ini) + 1
            prefix = "" if texto[linea_ini:ini].strip() == "" else "..."
            partes.append(f"- [{nombre}] ({ruta}): {prefix}{f}")
        partes.append("")    # separador visual entre notas
    return "\n".join(partes)


def buscar_archivos(argumento: str, _raices: list | None = None) -> str:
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
    honestamente (Jass debe REPORTAR, no rellenar)."""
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
        patron_contenido_l = (cuerpo.strip('"') or cuerpo).lower()
        tokens = [t for t in re.split(r"[^\wáéíóúñü]+", patron_contenido_l)
                  if len(t) >= 3 and t not in _STOPWORDS]
    else:
        patron_contenido_l = ""

    # Frase exacta entre comillas ("plan septiembre")
    m = re.search(r'"([^"]+)"', body)
    frase_exacta = m.group(1).lower() if m else ""
    # Extensiones pedidas (.pdf, .md...)
    ext_ok = {t.strip(".").lower() for t in re.findall(r"(?<!\w)\.([A-Za-z0-9]{1,8})\b", body)}
    # Tokens de nombre significativos (≥3 letras, sin stopwords)
    if not modo_texto:
        tokens = [t for t in re.split(r"[^\wáéíóúñü]+", body.lower())
                  if len(t) >= 3 and t not in _STOPWORDS]

    if modo_texto and not tokens:
        if not patron_contenido_l:
            return "Format error: 'texto:' needs a word to search in content."
        tokens = [patron_contenido_l]

    hallazgos = []               # (score, ruta_str, size, mtime)
    escaneados = 0
    lecturas = 0
    dirs_barridos = set()        # Ronda 24.1: no re-escanear carpetas compartidas
    for raiz in limpias:
        if not raiz.exists():
            continue
        # Barrido con os.walk
        for dirpath, dirnames, filenames in os.walk(raiz):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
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
                    if Path(nombre).suffix.lower() not in TEXTO_EXT or st.st_size > LIMITE_BYTES:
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
            if escaneados > MAX_ESCANEADOS or (modo_texto and lecturas > MAX_LECTURAS_TEXTO):
                break
        # Ronda 34: también se corta entre raíces al agotar las LECTURAS (antes
        # se seguía abriendo la siguiente raíz y se incrementaba el contador
        # sin poder leer nada, gastando tiempo en vano).
        if escaneados > MAX_ESCANEADOS or (modo_texto and lecturas > MAX_LECTURAS_TEXTO):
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


def guardar_nota(argumento: str, directorio: Path | None = None) -> str:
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

    nombre = sanitizar_titulo(titulo)
    fecha = time.strftime("%Y-%m-%d")
    ruta = destino / f"{fecha} - {nombre}.md"
    cuerpo = (
        "---\n"
        "tags:\n"
        "  - jass\n"
        "  - nota-jass\n"
        "---\n\n"
        f"# {titulo}\n\n"
        f"> Nota escrita por Jass el {fecha} (Ronda 14).\n\n"
        f"{contenido}\n"
    )
    ruta.write_text(cuerpo, encoding="utf-8")
    return f"Saved note in the second brain: {ruta}"
