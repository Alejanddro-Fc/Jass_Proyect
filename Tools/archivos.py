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

# Topes del barrido (antes vivian dentro de la funcion; ahora son constantes
# del modulo para poder probarlos y ajustarlos sin tocar la logica).
MAX_ESCANEADOS = 20000      # tope de archivos barridos (no escanear eterno)
MAX_ESCANEADOS_PROFUNDO = 120000  # busqueda profunda / fallback (nombre literal)
MAX_LECTURAS_TEXTO = 1200   # tope de archivos leidos en modo contenido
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
        # Fallback profundo: si no se encontro en raices por defecto, ampliar
        # automaticamente a ubicaciones comunes del sistema (Windows, Users, etc.).
        if not raiz_override and _raices is None and not modo_texto:
            raices_fb = []
            for cand in [Path.home(), Path('C:/Users'), Path('C:/Windows'),
                         Path('C:/ProgramData'), Path('C:/Program Files'),
                         Path('C:/Program Files (x86)')]:
                try:
                    if cand.exists():
                        raices_fb.append(cand)
                except Exception:
                    pass
            # agregar otras unidades fijas (D:/, E:/, ...)
            for letter in 'DEFGHIJKLMNOPQRSTUVWXYZ':
                d = Path(f'{letter}:/')
                try:
                    if d.exists():
                        raices_fb.append(d)
                except Exception:
                    pass
            # quitar las que ya se buscaron
            ya = {os.path.normcase(str(p)) for p in limpias}
            raices_fb = [p for p in raices_fb if os.path.normcase(str(p.resolve())) not in ya]
            if raices_fb:
                # re-scan profundo (reutiliza la misma funcion con raices ampliadas)
                return buscar_archivos(argumento, _raices=raices_fb)

        modo = "contenido" if modo_texto else "nombre"
        return (f"Nothing found for '{argumento}' (by {modo}, roots: "
                f"{', '.join(str(r) for r in limpias)}). Do NOT invent a "
                "path: report 'not found' honestly. Try 'en:C:\\\\carpeta | nombre' "
                "to search in a specific folder, or a broader name/keyword.")
    seen, unicos = set(), []
    for score, ruta, tam, mtime in sorted(hallazgos, key=lambda h: (-h[0], -h[3])):
        ruta_l = ruta.lower()
        if ruta_l in seen:
            continue
        seen.add(ruta_l)
        # La ruta proviene de os.walk + os.stat: existe; se omite exists() redundante.
        unicos.append((score, ruta, tam, mtime))
        if len(unicos) >= config.BUSQUEDA_RESULTADOS_MAX:
            break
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



def _buscar_es_everything(nombre_literal, max_resultados=20):
    # Usa Everything (es.exe) si esta disponible: indice NTFS instantaneo.
    # Devuelve lista de tuplas (ruta, tam, mtime) o None si no disponible/falla.
    try:
        import subprocess as _sp, shutil
        es = shutil.which('es.exe') or shutil.which('es')
        if not es:
            # ubicaciones comunes
            for cand in [r"C:\Program Files\Everything\es.exe", r"C:\Program Files (x86)\Everything\es.exe"]:
                if os.path.exists(cand):
                    es = cand
                    break
        if not es:
            return None
        name = (nombre_literal or '').strip().strip('"')
        if not name:
            return None
        # -n limita resultados, -p rutas completas
        r = _sp.run([es, '-n', str(int(max_resultados)), '-p', name],
                    capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            return None
        items = []
        for ln in (r.stdout or '').splitlines():
            ruta = ln.strip().strip('"')
            if not ruta or not os.path.exists(ruta):
                continue
            try:
                st = os.stat(ruta)
                items.append((ruta, st.st_size, st.st_mtime))
            except OSError:
                continue
        return items
    except Exception:
        return None


def _buscar_indice_windows_sinscope(argumento, nombre_literal, ext_ok, max_resultados):
    # Busqueda rapida en todo el indice (sin scope) para nombres literales.
    # Precisa para nombre exacto; evita recorrer disco.
    try:
        import subprocess as _sp
        where = []
        if nombre_literal:
            nombre = nombre_literal.replace("'", "''")
            where.append("(System.FileName = '" + nombre + "' OR System.FileName LIKE '%" + nombre.replace("%", "") + "%')")
        else:
            return None
        if ext_ok:
            exts = []
            for e in list(ext_ok)[:5]:
                ee = re.sub(r"[^A-Za-z0-9]", "", e)
                if ee:
                    exts.append("System.FileExtension = '." + ee.lower() + "'")
            if exts:
                where.append("(" + " OR ".join(exts) + ")")
        where_sql = " AND ".join(where)
        sql = ("SELECT TOP " + str(int(max_resultados)) + " System.ItemPathDisplay, System.Size "
               "FROM SystemIndex WHERE " + where_sql + " ORDER BY System.DateModified DESC")
        ps_lines = [
            "$conn = New-Object -ComObject ADODB.Connection",
            "$conn.Open(\"Provider=Search.CollatorDSO;Extended Properties='Application=Windows';\")",
            "$rs = New-Object -ComObject ADODB.Recordset",
            "$sql = @'",
            sql,
            "'@",
            "$rs.Open($sql, $conn)",
            "while (-not $rs.EOF) { $p=$rs.Fields.Item('System.ItemPathDisplay').Value; $z=$rs.Fields.Item('System.Size').Value; if ($null -ne $p) { Write-Output (\"$p|$z\") }; $rs.MoveNext() }",
            "$rs.Close(); $conn.Close()",
        ]
        ps = "\n".join(ps_lines)
        r = _sp.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            return None
        items = []
        for ln in (r.stdout or '').splitlines():
            ln = ln.strip()
            if not ln or '|' not in ln:
                continue
            ruta, tam = ln.rsplit('|', 1)
            ruta = ruta.strip()
            if not ruta:
                continue
            if not os.path.exists(ruta):
                fixes = [('\\\\Usuarios\\\\','\\\\Users\\\\'),('\\\\Documentos\\\\','\\\\Documents\\\\'),('\\\\Escritorio\\\\','\\\\Desktop\\\\'),('\\\\Descargas\\\\','\\\\Downloads\\\\'),('\\\\Imagenes\\\\','\\\\Pictures\\\\'),('\\\\Musica\\\\','\\\\Music\\\\')]
                ruta2 = ruta
                for a,b in fixes:
                    ruta2 = ruta2.replace(a,b)
                if os.path.exists(ruta2):
                    ruta = ruta2
                else:
                    continue
            try:
                tam_i = int(float(tam.strip())) if tam.strip() not in ('', 'None') else 0
            except Exception:
                tam_i = 0
            try:
                mtime = os.path.getmtime(ruta)
            except Exception:
                mtime = 0.0
            items.append((ruta, tam_i, mtime))
        return items
    except Exception:
        return None


def _buscar_indice_windows(argumento, raices, nombre_literal, tokens, ext_ok, frase_exacta, max_resultados):
    # Busqueda rapida por indice nativo de Windows (SystemIndex / Search.CollatorDSO).
    # Devuelve lista de tuplas (ruta, tam, mtime) o None si falla/no disponible.
    try:
        import subprocess as _sp
        where = []
        if nombre_literal:
            nombre = nombre_literal.replace("'", "''")
            where.append("(System.FileName = '" + nombre + "' OR System.FileName LIKE '%" + nombre.replace("%", "") + "%')")
        elif frase_exacta:
            # usar tokens (tolerante a guion/underscore/espacio) en vez de frase literal exacta
            toks = [p for p in re.split(r"[^0-9A-Za-z_\-]+", frase_exacta) if len(p) >= 2]
            likes = []
            for t in toks[:6]:
                tt = re.sub(r"[^0-9A-Za-z_\-]", "", t)
                if len(tt) < 2:
                    continue
                likes.append("System.FileName LIKE '%" + tt.replace("'", "''") + "%'")
            if likes:
                where.append("(" + " AND ".join(likes) + ")")
            else:
                frase = frase_exacta.replace("'", "''")
                where.append("System.FileName LIKE '%" + frase.replace("%", "") + "%'")
        elif tokens:
            likes = []
            for t in tokens[:6]:
                tt = re.sub(r"[^0-9A-Za-z_\-]", "", t)
                if len(tt) < 2:
                    continue
                likes.append("System.FileName LIKE '%" + tt.replace("'", "''") + "%'")
            if likes:
                where.append("(" + " AND ".join(likes) + ")")
        if ext_ok:
            exts = []
            for e in list(ext_ok)[:5]:
                ee = re.sub(r"[^A-Za-z0-9]", "", e)
                if ee:
                    exts.append("System.FileExtension = '." + ee.lower() + "'")
            if exts:
                where.append("(" + " OR ".join(exts) + ")")
        if not where:
            return None

        scope_parts = []
        for rr in raices[:6]:
            try:
                rp = str(Path(rr).resolve())
            except Exception:
                continue
            if os.path.exists(rp):
                rp2 = rp.replace("'", "''").replace("/", "\\")
                scope_parts.append("SCOPE='file:" + rp2 + "'")
        if not scope_parts:
            return None

        where_sql = " AND ".join(where) + " AND (" + " OR ".join(scope_parts) + ")"
        sql = ("SELECT TOP " + str(int(max_resultados)) + " System.ItemPathDisplay, System.Size "
               "FROM SystemIndex WHERE " + where_sql + " ORDER BY System.DateModified DESC")

        ps_lines = [
            "$conn = New-Object -ComObject ADODB.Connection",
            "$conn.Open(\"Provider=Search.CollatorDSO;Extended Properties='Application=Windows';\")",
            "$rs = New-Object -ComObject ADODB.Recordset",
            "$sql = @'",
            sql,
            "'@",
            "$rs.Open($sql, $conn)",
            "while (-not $rs.EOF) { $p=$rs.Fields.Item('System.ItemPathDisplay').Value; $z=$rs.Fields.Item('System.Size').Value; if ($null -ne $p) { Write-Output (\"$p|$z\") }; $rs.MoveNext() }",
            "$rs.Close(); $conn.Close()",
        ]
        ps = "\n".join(ps_lines)

        r = _sp.run(['powershell', '-NoProfile', '-Command', ps],
                    capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            return None
        items = []
        for ln in (r.stdout or '').splitlines():
            ln = ln.strip()
            if not ln or '|' not in ln:
                continue
            ruta, tam = ln.rsplit('|', 1)
            ruta = ruta.strip()
            if not ruta:
                continue
            # El indice puede devolver rutas localizadas (Usuarios/Documentos) que no existen como path real.
            if not os.path.exists(ruta):
                fixes = [
                    ('\\Usuarios\\', '\\Users\\'),
                    ('\\Documentos\\', '\\Documents\\'),
                    ('\\Escritorio\\', '\\Desktop\\'),
                    ('\\Descargas\\', '\\Downloads\\'),
                    ('\\Imagenes\\', '\\Pictures\\'),
                    ('\\Videos\\', '\\Videos\\'),
                    ('\\Musica\\', '\\Music\\'),
                ]
                ruta2 = ruta
                for a,b in fixes:
                    ruta2 = ruta2.replace(a,b)
                if os.path.exists(ruta2):
                    ruta = ruta2
                else:
                    continue
            try:
                tam_i = int(float(tam.strip())) if tam.strip() not in ('', 'None') else 0
            except Exception:
                tam_i = 0
            try:
                mtime = os.path.getmtime(ruta)
            except Exception:
                mtime = 0.0
            items.append((ruta, tam_i, mtime))
        return items
    except Exception:
        return None


def buscar_archivos(argumento: str, _raices: list | None = None) -> str:
    """Ronda 24: busqueda REAL en los archivos de Aaron. Devuelve SOLO rutas
    que existen, ordenadas por relevancia (max. BUSQUEDA_RESULTADOS_MAX).

    Formas del argumento (las escribe el cerebro):
      - 'notas dieta gym'        -> por NOMBRE (tokens en el nombre del archivo)
      - '"plan septiembre"'      -> frase EXACTA entre comillas en el nombre
      - 'contrato .pdf'          -> filtro por extension (.pdf, .md, .png...)
      - 'texto:proteina'         -> por CONTENIDO (lee archivos de texto)
      - 'nombre:archivo.ext'     -> nombre literal
      - 'en:C:\\ruta | nombre'    -> buscar en una raiz especifica

    Nunca inventa: cada ruta de salida sale de un barrido real del disco.
    Si no hay nada, lo dice honestamente (Jass debe REPORTAR, no rellenar)."""
    argumento = str(argumento or "").strip()
    if not argumento:
        return ("Format error: describe what to find - name words "
                "(e.g. 'contrato gym'), an exact phrase in quotes, an "
                "extension ('.pdf'), or 'texto:palabra' to search content.")

    # -- Parseo del argumento ----------------------------------------
    body = argumento.strip()
    # Prefijo opcional de raiz: "en:C:\Users | archivo" o "raiz:C:\ | archivo"
    raiz_override = None
    mroot = re.match(r'^(?:en|raiz|root)\s*:\s*(.+?)(?:\s*[|]\s+|\s{2,})(.+)$', body, re.IGNORECASE)
    if mroot:
        raiz_override = mroot.group(1).strip().strip('"')
        body = mroot.group(2).strip()

    # Heuristica: si el argumento contiene una ruta Windows existente (C:\..., C:/...),
    # usarla como raiz y quitarla de la consulta. Ayuda cuando el LLM pasa
    # "cbs.txt en C:/Windows" o "C:\Windows\INF archivo.inf".
    if not raiz_override:
        mpath = re.search(r'([A-Za-z]:[\\/][^\s"|*?<>]+)', body)
        if mpath:
            cand = mpath.group(1).rstrip('.,;')
            if os.path.isfile(cand):
                raiz_override = str(Path(cand).parent)
                body = Path(cand).name
            elif os.path.isdir(cand):
                raiz_override = cand
                body = (body[:mpath.start()] + body[mpath.end():]).strip()
                body = re.sub(r'^(en|in|dentro de|somewhere in|under)\s+', '', body, flags=re.IGNORECASE).strip()
                body = re.sub(r'\s+(en|in|dentro de|somewhere in|under)\s*$', '', body, flags=re.IGNORECASE).strip()
                if not body:
                    body = Path(cand).name

    if raiz_override:
        raices = [Path(raiz_override)]
    else:
        raices = list(_raices) if _raices is not None else list(config.BUSQUEDA_RAICES)
    # Ronda 24.1: solo se eliminan duplicados EXACTOS.
    limpias = []
    vistos = set()
    for r in raices:
        rp = Path(r).resolve()
        clave = os.path.normcase(str(rp))
        if clave in vistos:
            continue
        vistos.add(clave)
        limpias.append(rp)

    modo_texto = body.lower().startswith("texto:")
    modo_nombre = body.lower().startswith("nombre:")
    if modo_nombre:
        body = body[len("nombre:"):].strip()
    if modo_texto:
        cuerpo = body[len("texto:"):].strip()
        patron_contenido_l = (cuerpo.strip('"') or cuerpo).lower()
        tokens = [t for t in re.split(r"[^\wáéíóúñüÁÉÍÓÚÑÜ]+", patron_contenido_l)
                  if len(t) >= 3 and t not in _STOPWORDS]
    else:
        patron_contenido_l = ""

    # Frase exacta entre comillas ("plan septiembre")
    m = re.search(r'"([^"]+)"', body)
    frase_exacta = m.group(1).lower() if m else ""

    # Nombre de archivo literal: sin espacios y con extension/punto (ej. cbs.txt,
    # 29967...exe.601.1081). Activa matching fuerte y busqueda mas profunda.
    body_s = body.strip().strip('"')
    parece_nombre_archivo = ((" " not in body_s) and ("." in body_s) and len(body_s) >= 3)
    nombre_literal = body_s.lower() if parece_nombre_archivo else ""

    # Extensiones pedidas (.pdf, .md...) - NO extraer si parece nombre literal
    ext_ok = set()
    if not parece_nombre_archivo:
        ext_ok = {t.strip(".").lower() for t in re.findall(r"(?<!\w)\.([A-Za-z0-9]{1,8})\b", body)}

    # Tokens de nombre significativos (>=3 letras, sin stopwords)
    if not modo_texto:
        tokens = [t for t in re.split(r"[^\wáéíóúñüÁÉÍÓÚÑÜ]+", body.lower())
                  if len(t) >= 3 and t not in _STOPWORDS]

    if modo_texto and not tokens:
        if not patron_contenido_l:
            return "Format error: 'texto:' needs a word to search in content."
        tokens = [patron_contenido_l]

    # Optimizacion: precomputar una sola vez
    frase_norm = ""
    if frase_exacta:
        frase_norm = re.sub(r"\s+", " ", re.sub(r"[_\-.]+", " ", frase_exacta)).strip()
    now_recent = time.time() - 7 * 86400
    tope_scan = MAX_ESCANEADOS_PROFUNDO if (parece_nombre_archivo or frase_exacta) else MAX_ESCANEADOS

    # Ruta rapida: indice nativo de Windows (lexico/metadatos).
    # Cubre ubicaciones indexadas (Documents/vault, etc.). Para raices no indexadas
    # (p.ej. Desktop/Proyectos.py) seguimos con walk abajo y fusionamos.
    idx_hits = []
    idx_covered = set()
    if not modo_texto:
        idx = _buscar_indice_windows(argumento, limpias, nombre_literal, tokens, ext_ok, frase_exacta, config.BUSQUEDA_RESULTADOS_MAX)
        if idx is None:
            idx = []
            # Index no disponible: intentar sin scope solo para nombre literal (rapido, preciso)
            if nombre_literal:
                idx2 = _buscar_indice_windows_sinscope(argumento, nombre_literal, ext_ok, config.BUSQUEDA_RESULTADOS_MAX)
                if idx2:
                    idx = idx2
        else:
            # Index disponible: para nombre literal, tambien probar sin scope para cubrir
            # ubicaciones indexadas fuera de las raices por defecto.
            if nombre_literal:
                idx2 = _buscar_indice_windows_sinscope(argumento, nombre_literal, ext_ok, config.BUSQUEDA_RESULTADOS_MAX)
                if idx2:
                    seenp = {p.lower() for p, _, _ in idx}
                    for it in idx2:
                        if it[0].lower() not in seenp:
                            idx.append(it)
                            seenp.add(it[0].lower())
        # Everything (es.exe) como indice NTFS alternativo (muy rapido, global) para nombres literales.
        if nombre_literal and not modo_texto:
            es_hits = _buscar_es_everything(nombre_literal, config.BUSQUEDA_RESULTADOS_MAX)
            if es_hits:
                seenp = {p.lower() for p, _, _ in (idx or [])}
                if idx is None:
                    idx = []
                for it in es_hits:
                    if it[0].lower() not in seenp:
                        idx.append(it)
                        seenp.add(it[0].lower())
        if idx:
            idx_hits = idx
            # Considerar cubiertas por indice las raices bajo Documents (normalmente indexadas).
            for r0 in limpias:
                rl = str(r0).lower().replace('/', '\\')
                if '\\documents' in rl or rl.endswith('\\documents'):
                    idx_covered.add(rl)
        # Nota: no saltamos el walk: el indice puede estar incompleto.
        # Conservamos idx_hits para fusionarlos despues (aporta resultados indexados fuera de raices).
    hallazgos = []
    escaneados = 0
    lecturas = 0
    dirs_barridos = set()        # Ronda 24.1: no re-escanear carpetas compartidas
    for raiz in limpias:
        if not raiz.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(raiz):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            dp = os.path.normcase(os.path.abspath(dirpath))
            if dp in dirs_barridos:
                dirnames[:] = []
                continue
            dirs_barridos.add(dp)
            for fn in filenames:
                escaneados += 1
                if escaneados > tope_scan:
                    break
                nombre = fn
                nb = nombre.lower()
                ext = os.path.splitext(nb)[1]
                ext_sin_punto = ext.lstrip(".")
                if ext_ok and ext_sin_punto not in ext_ok:
                    continue
                ruta_str = os.path.join(dirpath, nombre)
                try:
                    st = os.stat(ruta_str)
                except OSError:
                    continue

                match = None
                if modo_texto:
                    if ext not in TEXTO_EXT or st.st_size > LIMITE_BYTES:
                        continue
                    lecturas += 1
                    if lecturas > MAX_LECTURAS_TEXTO:
                        break
                    try:
                        with open(ruta_str, "r", encoding="utf-8", errors="ignore") as f:
                            contenido = f.read()
                    except Exception:
                        continue
                    cl = contenido.lower()
                    if patron_contenido_l in cl or (tokens and any(t in cl for t in tokens)):
                        match = 4.0
                        if not tokens and patron_contenido_l in cl:
                            match = 4.5
                else:
                    # Coincidencia fuerte: nombre literal completo
                    if nombre_literal:
                        stem = os.path.splitext(nb)[0]
                        if nombre_literal == nb or nombre_literal == stem:
                            match = 10.0
                        elif nombre_literal in nb or (len(stem) >= 4 and nombre_literal in stem):
                            match = 8.0
                        elif len(stem) >= 4 and stem in nombre_literal and len(stem) >= len(nombre_literal) * 0.6:
                            match = 6.0
                    if frase_exacta:
                        nombre_norm = re.sub(r"\s+", " ", re.sub(r"[_\-.]+", " ", nb)).strip()
                        if not frase_norm or frase_norm not in nombre_norm:
                            continue
                    if tokens:
                        if all(t in nb for t in tokens):
                            match = max(match or 0, 4.0)
                        else:
                            co = sum(1 for t in tokens if t in nb)
                            if co == 0:
                                if match is None:
                                    continue
                            else:
                                # Para nombre literal exigir cobertura alta (evita 'exe' matcheando todo)
                                min_co = max(2, len(tokens) - 1) if nombre_literal else 1
                                if co >= min_co:
                                    match = max(match or 0, 2.0 + 0.5 * co)
                                elif match is None:
                                    continue
                    else:
                        if match is None:
                            match = 2.0

                if match is None:
                    continue
                mtime = st.st_mtime
                if mtime > now_recent:
                    match += 0.5
                hallazgos.append((match, ruta_str, st.st_size, mtime))
            if escaneados > tope_scan or (modo_texto and lecturas > MAX_LECTURAS_TEXTO):
                break
        if escaneados > tope_scan or (modo_texto and lecturas > MAX_LECTURAS_TEXTO):
            break

    # Fusionar resultados del indice (si hubo) con los del walk.
    if idx_hits:
        vistos = {ruta.lower() for _, ruta, _, _ in hallazgos}
        for ruta, tam, mt in idx_hits:
            rl = ruta.lower()
            if rl in vistos:
                continue
            vistos.add(rl)
            nombre_e = os.path.basename(rl)
            base_e = os.path.splitext(nombre_e)[0]
            m = 0.0
            if nombre_literal and (rl.endswith(nombre_literal.lower()) or nombre_e == nombre_literal.lower()):
                m = 6.0
            elif nombre_literal and nombre_literal.lower() in nombre_e:
                m = 4.5
            elif frase_exacta and frase_exacta.lower() in base_e:
                m = 4.0
            elif tokens:
                tt = [t for t in tokens if len(t) >= 2]
                if tt:
                    hits = sum(1 for t in tt if t in nombre_e or t in base_e)
                    if hits:
                        m = 2.0 + (hits / len(tt))
            if m <= 0:
                m = 1.0
            hallazgos.append((m, ruta, tam, mt))

    if not hallazgos:
        # Fallback profundo: ampliar automaticamente a ubicaciones comunes del sistema.
        if not raiz_override and _raices is None and not modo_texto:
            # Para nombre literal: usar busqueda nativa de Windows (rapida, por nombre)
            if nombre_literal:
                try:
                    import subprocess as _sp
                    nombre_buscar = body_s.strip('"')
                    rutas = []
                    # 1) Intento rapido: Everything (es.exe) si existe (indice NTFS global)
                    es_fb = _buscar_es_everything(nombre_literal, config.BUSQUEDA_RESULTADOS_MAX)
                    if es_fb:
                        def _fmt_tam(t: int) -> str:
                            if t >= 1_048_576:
                                return f"{t / 1_048_576:.1f} MB"
                            if t >= 1_024:
                                return f"{t / 1_024:.0f} KB"
                            return f"{t} B"
                        cab = (f"FOUND {len(es_fb[:config.BUSQUEDA_RESULTADOS_MAX])} file(s) for '{argumento}' "
                               f"(Everything index, name match), all verified to exist. Best first:")
                        return "\n".join([cab] + [f"- {ruta} | {_fmt_tam(tam)} | {time.strftime('%Y-%m-%d', time.localtime(mt)) if mt else '----'}" for ruta, tam, mt in es_fb[:config.BUSQUEDA_RESULTADOS_MAX]])
                    # 2) Intento rapido: indice nativo Windows sin scope (cubre lo indexado)
                    idx_fb = _buscar_indice_windows_sinscope(argumento, nombre_literal, ext_ok, config.BUSQUEDA_RESULTADOS_MAX)
                    if idx_fb:
                        def _fmt_tam(t: int) -> str:
                            if t >= 1_048_576:
                                return f"{t / 1_048_576:.1f} MB"
                            if t >= 1_024:
                                return f"{t / 1_024:.0f} KB"
                            return f"{t} B"
                        cab = (f"FOUND {len(idx_fb[:config.BUSQUEDA_RESULTADOS_MAX])} file(s) for '{argumento}' "
                               f"(Windows index, name/metadata match), all verified to exist. Best first:")
                        return "\n".join([cab] + [f"- {ruta} | {_fmt_tam(tam)} | {time.strftime('%Y-%m-%d', time.localtime(mt)) if mt else '----'}" for ruta, tam, mt in idx_fb[:config.BUSQUEDA_RESULTADOS_MAX]])
                    # Buscar por raices prioritarias (evita timeout de C:\ completo)
                    roots_ps = ["C:\\Windows", "C:\\ProgramData", "C:\\Users", "C:\\Program Files", "C:\\Program Files (x86)"]
                    for root_ps in roots_ps:
                        if not os.path.exists(root_ps):
                            continue
                        ps = (
                            "Get-ChildItem -Path '" + root_ps.replace("'", "''") + "' -Filter '" + nombre_buscar.replace("'", "''") + "' "
                            "-Recurse -Force -ErrorAction SilentlyContinue | "
                            "Select-Object -First 20 -ExpandProperty FullName"
                        )
                        try:
                            r = _sp.run(['powershell', '-NoProfile', '-Command', ps],
                                        capture_output=True, text=True, timeout=15)
                        except Exception:
                            continue
                        rutas.extend([ln.strip() for ln in (r.stdout or '').splitlines() if ln.strip()])
                        if rutas:
                            break
                    # tambien intentar con comodin si no hubo resultado exacto (evitar para nombres muy especificos/largos)
                    if not rutas and '.' in nombre_buscar and len(nombre_buscar) <= 60:
                        stem = os.path.splitext(nombre_buscar)[0]
                        for root_ps in roots_ps:
                            if not os.path.exists(root_ps):
                                continue
                            ps2 = (
                                "Get-ChildItem -Path '" + root_ps.replace("'", "''") + "' -Filter '*" + stem.replace("'", "''") + "*' "
                                "-Recurse -Force -ErrorAction SilentlyContinue | "
                                "Select-Object -First 20 -ExpandProperty FullName"
                            )
                            try:
                                r2 = _sp.run(['powershell', '-NoProfile', '-Command', ps2],
                                             capture_output=True, text=True, timeout=15)
                            except Exception:
                                continue
                            rutas.extend([ln.strip() for ln in (r2.stdout or '').splitlines() if ln.strip()])
                            if rutas:
                                break
                    if rutas:
                        unicos = []
                        seen = set()
                        for ruta in rutas:
                            rl = ruta.lower()
                            if rl in seen:
                                continue
                            seen.add(rl)
                            try:
                                st = os.stat(ruta)
                                unicos.append((0, ruta, st.st_size, st.st_mtime))
                            except OSError:
                                continue
                        if unicos:
                            def _fmt_tam(t: int) -> str:
                                if t >= 1_048_576:
                                    return f"{t / 1_048_576:.1f} MB"
                                if t >= 1_024:
                                    return f"{t / 1_024:.0f} KB"
                                return f"{t} B"
                            cab = (f"FOUND {len(unicos)} file(s) for '{argumento}' "
                                   f"(deep name match, Windows search), all verified to exist. Best first:")
                            return "\n".join([cab] + [f"- {ruta} | {_fmt_tam(tam)} | {time.strftime('%Y-%m-%d', time.localtime(mt))}" for _score, ruta, tam, mt in unicos[:config.BUSQUEDA_RESULTADOS_MAX]])
                except Exception:
                    pass

            raices_fb = []
            # Prioridad: sistema primero (Windows/ProgramData), luego usuarios, luego otros discos.
            for cand in [Path('C:/Windows'), Path('C:/ProgramData'),
                         Path('C:/Program Files'), Path('C:/Program Files (x86)'),
                         Path('C:/Users'), Path.home()]:
                try:
                    if cand.exists():
                        raices_fb.append(cand)
                except Exception:
                    pass
            for letter in 'DEFGHIJKLMNOPQRSTUVWXYZ':
                d = Path(f'{letter}:/')
                try:
                    if d.exists():
                        raices_fb.append(d)
                except Exception:
                    pass
            ya = {os.path.normcase(str(p)) for p in limpias}
            filtradas = []
            for p in raices_fb:
                rp = os.path.normcase(str(p.resolve()))
                if rp in ya:
                    continue
                if any(rp.startswith(y + os.sep) for y in ya):
                    continue
                filtradas.append(p)
                ya.add(rp)
            if filtradas:
                return buscar_archivos(argumento, _raices=filtradas)

        modo = "contenido" if modo_texto else "nombre"
        return (f"Nothing found for '{argumento}' (by {modo}, roots: "
                f"{', '.join(str(r) for r in limpias)}). Do NOT invent a "
                "path: report 'not found' honestly. Try 'en:C:\\\\carpeta | nombre' "
                "to search in a specific folder, or a broader name/keyword.")

    seen, unicos = set(), []
    for score, ruta, tam, mtime in sorted(hallazgos, key=lambda h: (-h[0], -h[3])):
        ruta_l = ruta.lower()
        if ruta_l in seen:
            continue
        seen.add(ruta_l)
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
    return "\\n".join(
        [cab] +
        [f"- {ruta} | {_fmt_tam(tam)} | {time.strftime('%Y-%m-%d', time.localtime(mt))}"
         for _score, ruta, tam, mt in unicos])


def leer_archivo(ruta: str) -> str:
    """Lee un archivo local de texto y devuelve un an�lisis breve + contenido.
    Pensado para que Jass pueda 'leer y analizar' un archivo que ya localiz�.
    No inventa: si la ruta no existe o no es texto legible, lo reporta."""
    ruta = str(ruta or "").strip().strip('"')
    if not ruta:
        return "Format error: provide a file path to read."
    p = Path(ruta)
    if not p.exists():
        return f"Error: file not found: {ruta}"
    if not p.is_file():
        return f"Error: not a file: {ruta}"
    try:
        st = p.stat()
    except OSError as e:
        return f"Error: cannot stat file: {e}"
    if st.st_size > LIMITE_BYTES:
        return (f"Error: file too large to read fully ({st.st_size} bytes). "
                f"Limit is {LIMITE_BYTES} bytes.")
    ext = p.suffix.lower()
    if ext not in TEXTO_EXT and ext not in {".md", ".txt"}:
        # intentar leer igual si parece texto peque�o
        pass
    try:
        texto = p.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"Error: could not read file: {e}"
    lineas = texto.splitlines()
    palabras = len(texto.split())
    encabezados = [l.strip() for l in lineas if l.startswith("#")][:8]
    preview = texto[:4000]
    truncado = "\n...[truncated]..." if len(texto) > 4000 else ""
    cab = [
        f"FILE: {p}",
        f"Size: {st.st_size} B | Lines: {len(lineas)} | Words: {palabras}",
    ]
    if encabezados:
        cab.append("Headings: " + " | ".join(encabezados))
    cab.append("---")
    cab.append(preview + truncado)
    return "\n".join(cab)


def abrir_archivo(ruta: str) -> str:
    """Abre un archivo local con la aplicaci�n predeterminada de Windows
    (lo muestra en pantalla). Devuelve confirmaci�n o error."""
    ruta = str(ruta or "").strip().strip('"')
    if not ruta:
        return "Format error: provide a file path to open."
    p = Path(ruta)
    if not p.exists():
        return f"Error: file not found: {ruta}"
    try:
        os.startfile(str(p))  # type: ignore[attr-defined]
        return f"Opened on screen: {p}"
    except Exception as e:
        return f"Error: could not open file: {e}"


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
