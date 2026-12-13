# funct.py - Web/info helpers for Jass (search, read URLs, YouTube transcripts, PDFs, etc.)
# Functions return errors on failure rather than inventing data.

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
_MAX_BYTES = 2_000_000          # tope de descarga por página (~2 MB)
_TIPOS_TEXTO = {"text/html", "application/xhtml+xml", "text/plain",
                "text/xml", "application/xml", "application/json"}
# Por seguridad, leer_url/investigar NO pueden tocar la red local (localhost,
# 192.168.x, 169.254.x...): el modelo podría ser engañado para sondear tu
# router o servicios internos. Si algún día NECESITAS leer una página local,
# ponlo en True a mano.
LEER_URL_RED_LOCAL = False
_IDIOMAS_TRANSCRIPCION = ("es", "es-MX", "es-ES", "en")


# ── Utilidades de texto ────────────────────────────────────────

def _recortar_texto(texto: str, limite: int, etiqueta: str = "text") -> str:
    """Recorta por límite de caracteres AVISANDO y sin partir palabras.

    Antes se hacía `texto[:6000]` a secas: cortaba a mitad de palabra y no
    dejaba rastro de que faltaba información (el modelo podía creer que la
    página terminaba ahí).
    """
    texto = str(texto or "")
    if len(texto) <= limite:
        return texto
    corte = texto.rfind(" ", 0, limite)
    if corte < int(limite * 0.6):        # sin espacios razonables: corte duro
        corte = limite
    recortado = texto[:corte].rstrip()
    return (recortado
            + f"\n[... {etiqueta} truncated: {len(recortado)} of {len(texto)} "
              f"characters shown]")


# ── Validación de URLs ─────────────────────────────────────────

def _ip_privada(ip) -> bool:
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_reserved or ip.is_multicast or ip.is_unspecified)


def _host_privado(host: str) -> bool:
    """¿El host es local/privado? (literal IP, localhost o resuelto por DNS)."""
    import ipaddress
    import socket
    host = (host or "").strip().strip("[]").lower().rstrip(".")
    if not host:
        return True
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return _ip_privada(ipaddress.ip_address(host))
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False                     # sin DNS: urlopen dará el error real
    for info in infos:
        try:
            if _ip_privada(ipaddress.ip_address(info[4][0].split("%")[0])):
                return True
        except ValueError:
            continue
    return False


def _url_segura(url: str) -> tuple[bool, str]:
    """(permitida, motivo). Solo http/https y, por defecto, hosts públicos."""
    partes = urllib.parse.urlsplit(str(url))
    if partes.scheme.lower() not in ("http", "https"):
        return False, "only http:// and https:// URLs"
    host = partes.hostname or ""
    if not host:
        return False, "the URL has no host"
    if not LEER_URL_RED_LOCAL and _host_privado(host):
        return False, ("blocked: local/private address (loopback, LAN, link-local). "
                       "Set funct.LEER_URL_RED_LOCAL = True only if you trust the call.")
    return True, ""


class _RedireccionSegura(urllib.request.HTTPRedirectHandler):
    """Rechaza redirecciones hacia la red local (una URL pública puede
    redirigir a 127.0.0.1/169.254.x para saltarse la validación inicial)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        ok, motivo = _url_segura(newurl)
        if not ok:
            raise urllib.error.HTTPError(
                newurl, code, f"redirect blocked: {motivo}", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _contexto_ssl():
    """Contexto TLS con las raíces de certifi si está disponible.

    En este equipo el almacén de certificados de Windows no basta para
    urllib (CERTIFICATE_VERIFY_FAILED con example.com), mientras que requests
    funciona porque usa certifi. Sin esto, leer_url quedaba inservible aunque
    la red estuviera bien. Si certifi no está, se usa el contexto del sistema.
    """
    try:
        import ssl
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


def _abridor():
    manejadores = [_RedireccionSegura()]
    ctx = _contexto_ssl()
    if ctx is not None:
        manejadores.append(urllib.request.HTTPSHandler(context=ctx))
    return urllib.request.build_opener(*manejadores)


def _abrir(req, timeout: int = 20):
    """Abre una petición con redirecciones seguras y TLS de certifi."""
    return _abridor().open(req, timeout=timeout)


def _leer_bytes(resp, tope: int = _MAX_BYTES) -> tuple[bytes, bool]:
    """Lee el cuerpo en trozos hasta `tope` bytes. Devuelve (datos, cortado)."""
    trozos, total = [], 0
    while True:
        trozo = resp.read(65536)
        if not trozo:
            return b"".join(trozos), False
        trozos.append(trozo)
        total += len(trozo)
        if total >= tope:
            return b"".join(trozos)[:tope], True


# ── Búsqueda web (DuckDuckGo) ──────────────────────────────────

def buscar_web(consulta: str, n: int = 6) -> str:
    """Busca en internet y devuelve hasta n resultados (título, URL, snippet)."""
    consulta = str(consulta).strip()
    if not consulta:
        return "Empty search query."
    try:
        from ddgs import DDGS
        with DDGS() as ddgs:
            resultados = list(ddgs.text(consulta, max_results=n))
    except Exception as e:
        return f"Search failed: {e}"
    if not resultados:
        return f"No results for '{consulta}'."
    lineas = []
    for i, r in enumerate(resultados, 1):
        titulo = (r.get("title") or "").strip()
        url = (r.get("href") or r.get("url") or "").strip()
        snippet = (r.get("body") or "").strip().replace("\n", " ")[:200]
        lineas.append(f"{i}. {titulo}\n   {url}\n   {snippet}")
    return "\n".join(lineas)


# ── Leer una URL (HTML -> texto legible, sin dependencias pesadas) ──

def _get_texto(url: str, max_chars: int = 4000, timeout: int = 20) -> str:
    """Descarga una URL y la convierte en texto plano legible (bs4).

    Lanza una excepción con motivo claro (URL no permitida, HTTP != 2xx, tipo
    no textual...) para que quien llame decida: leer_url la convierte en
    mensaje; investigar() sigue con las demás fuentes.
    """
    ok, motivo = _url_segura(url)
    if not ok:
        raise ValueError(f"{url}: {motivo}")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": _UA,
                 "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
                 "Accept-Language": "es-MX,es;q=0.9,en;q=0.8"},
    )
    with _abrir(req, timeout) as resp:
        if not 200 <= getattr(resp, "status", 200) < 300:
            raise RuntimeError(f"HTTP {resp.status} {resp.reason}")
        tipo = (resp.headers.get_content_type() or "").lower()
        if tipo and tipo not in _TIPOS_TEXTO:
            raise RuntimeError(f"not a readable page (content-type {tipo})")
        crudo, cortado_bytes = _leer_bytes(resp)
        charset = resp.headers.get_content_charset() or "utf-8"

    texto_crudo = crudo.decode(charset, errors="replace")
    if tipo in ("text/plain", "text/xml", "application/xml", "application/json"):
        titulo, texto = url, texto_crudo
    else:
        from bs4 import BeautifulSoup
        sopa = BeautifulSoup(texto_crudo, "html.parser")
        titulo = (sopa.title.get_text(strip=True) if sopa.title else "") or url
        for tag in sopa(["script", "style", "nav", "footer", "aside", "form"]):
            tag.decompose()
        parrafos = []
        for p in sopa.find_all(["h1", "h2", "h3", "p", "li"]):
            t = p.get_text(" ", strip=True)
            if len(t) > 25:
                parrafos.append(t)
        texto = "\n".join(parrafos)

    salida = f"{titulo}\n\n{texto}".strip()
    if not texto.strip():
        salida += f"\n[no readable text found in {url}]"
    if cortado_bytes:
        salida += (f"\n[... page download truncated at "
                   f"{_MAX_BYTES // 1024} KB; rest not read]")
    return _recortar_texto(salida, max_chars)


def leer_url(url: str) -> str:
    """Abre una página web y devuelve su contenido como texto legible."""
    url = str(url).strip().strip('"').strip("'")
    if not url.startswith(("http://", "https://")):
        return "Provide a full URL (https://...)."
    try:
        return _get_texto(url)
    except Exception as e:
        return f"Couldn't read {url}: {e}"


# ── YouTube ────────────────────────────────────────────────────

def _texto_snippet(s) -> str:
    """Texto de un fragmento, venga de la API 1.x (objeto) o de la clásica (dict)."""
    if isinstance(s, dict):
        return str(s.get("text") or "")
    return str(getattr(s, "text", "") or "")


def _transcripcion(video_id: str) -> str:
    """Transcripción completa del video, soportando youtube-transcript-api
    1.x (instancia + fetch) y la clásica (list_transcripts + find_transcript).

    En el entorno actual hay 1.2.6, donde list_transcripts YA NO EXISTE: el
    camino nuevo es el principal; el clásico queda como respaldo.
    """
    from youtube_transcript_api import YouTubeTranscriptApi

    errores: list[str] = []

    if hasattr(YouTubeTranscriptApi, "fetch"):        # API 1.x
        try:
            api = YouTubeTranscriptApi()
            try:
                crudo = api.fetch(video_id, languages=_IDIOMAS_TRANSCRIPCION)
            except Exception:
                crudo = api.fetch(video_id)            # idioma por defecto
            textos = [_texto_snippet(s) for s in crudo]
            if any(textos):
                return " ".join(t for t in textos if t)
        except Exception as e:
            errores.append(f"fetch: {e}")

    try:                                              # API clásica (<= 0.6)
        lista = YouTubeTranscriptApi.list_transcripts(video_id)
        try:
            ts = lista.find_transcript(_IDIOMAS_TRANSCRIPCION)
        except Exception:
            ts = next(iter(lista), None)
        if ts is not None:
            textos = [_texto_snippet(t) for t in ts.fetch()]
            if any(textos):
                return " ".join(t for t in textos if t)
    except Exception as e:
        errores.append(f"list_transcripts: {e}")

    raise RuntimeError(" | ".join(errores) or "empty transcript")


def youtube_transcript(url: str) -> str:
    """Extrae la transcripción de un video de YouTube (texto del video)."""
    url = str(url).strip().strip('"').strip("'")
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([\w-]{11})", url)
    if not m:
        return "That doesn't look like a YouTube URL."
    video_id = m.group(1)
    try:
        texto = _transcripcion(video_id)
        titulo = f"(video {video_id})"
        try:
            # Título real vía oEmbed (gratis, sin key)
            req = urllib.request.Request(
                f"https://www.youtube.com/oembed?url=https://youtu.be/{video_id}"
                "&format=json",
                headers={"User-Agent": _UA},
            )
            with _abrir(req, 10) as r:
                crudo, _ = _leer_bytes(r, 65536)
            titulo = json.loads(crudo.decode("utf-8")).get("title", titulo)
        except Exception:
            pass
        return _recortar_texto(f"Transcript of '{titulo}':\n{texto}", 6000,
                               "transcript")
    except Exception as e:
        return f"Couldn't fetch transcript for {url}: {e}"


# ── X / Twitter (sin API: vía fxtwitter, que devuelve JSON limpio) ──

def leer_x(url: str) -> str:
    """Lee el contenido de un tuit (vía la API pública de fxtwitter)."""
    url = str(url).strip().strip('"').strip("'")
    m = re.search(r"(?:twitter\.com|x\.com)/\w+/status/(\d+)", url)
    if not m:
        return "That doesn't look like a tweet URL (twitter.com/.../status/...)."
    tuit_id = m.group(1)
    try:
        req = urllib.request.Request(
            f"https://api.fxtwitter.com/status/{tuit_id}",
            headers={"User-Agent": _UA, "Accept": "application/json"},
        )
        with _abrir(req, 15) as r:
            crudo, _ = _leer_bytes(r, 1_000_000)
        datos = json.loads(crudo.decode("utf-8"))
        if not isinstance(datos, dict):
            return "Couldn't fetch tweet: unexpected response format."
        if datos.get("code") != 200:
            return f"Couldn't fetch tweet: {datos.get('message', 'unknown error')}"
        tuit = datos.get("tweet") or {}
        autor_datos = tuit.get("author") or {}
        autor = autor_datos.get("name", "?")
        handle = autor_datos.get("screen_name", "?")
        texto = tuit.get("text", "") or ""
        likes = tuit.get("likes", "?")
        retweets = tuit.get("retweets", "?")
        adjuntos = (tuit.get("media") or {}).get("all") or []
        if adjuntos:
            texto += f"\n[contiene {len(adjuntos)} imagen(es)/adjunto(s)]"
        return _recortar_texto(
            f"@{handle} ({autor}) · ♥{likes} 🔁{retweets}\n{texto}", 4000,
            "tweet")
    except Exception as e:
        return f"Couldn't fetch tweet: {e}"


# ── PDF local ──────────────────────────────────────────────────

def leer_pdf(ruta: str) -> str:
    """Extrae el texto de un archivo PDF local (primeras páginas)."""
    ruta = str(ruta).strip().strip('"').strip("'")
    p = Path(ruta)
    if not p.exists():
        return f"File not found: {ruta}"
    try:
        from pypdf import PdfReader
        lector = PdfReader(str(p))
        paginas = lector.pages
        limite = 6
        partes = [(pag.extract_text() or "") for pag in paginas[:limite]]
        texto = "\n\n".join(partes)
        aviso = f" — showing first {limite}" if len(paginas) > limite else ""
        salida = f"PDF '{p.name}' — {len(paginas)} páginas{aviso}:\n{texto}"
        return _recortar_texto(salida, 6000, "PDF text")
    except Exception as e:
        return f"Couldn't read PDF: {e}"


# ── CAGeero (Kick) ─────────────────────────────────────────────

def cageero_live() -> str:
    """Estado en tiempo real del stream de CAGeero en Kick.

    Ojo: kick.com/api/v2 es una API NO oficial (puede cambiar o ponerse
    detrás de Cloudflare); por eso se valida la forma del JSON antes de leer
    campos y cualquier fallo se devuelve como error explícito.
    """
    try:
        req = urllib.request.Request(
            "https://kick.com/api/v2/channels/cageero",
            headers={"User-Agent": _UA,
                     "Accept": "application/json",
                     "Accept-Language": "es-MX,es;q=0.9,en;q=0.8"},
        )
        with _abrir(req, 15) as resp:
            crudo, _ = _leer_bytes(resp, 1_000_000)
        canal = json.loads(crudo.decode("utf-8"))
    except Exception as e:
        return f"Error querying Kick API: {e}"
    if not isinstance(canal, dict):
        return "Error querying Kick API: unexpected response format."
    live = canal.get("livestream") or {}
    en_vivo = bool(live.get("is_live")) if isinstance(live, dict) else False
    seguidores = canal.get("followers_count", "?")
    if not en_vivo:
        return (f"CAGeero (kick.com/cageero): OFFLINE right now. "
                f"Followers: {seguidores}.")
    titulo = live.get("session_title") or "(no title)"
    viewers = live.get("viewer_count", "?")
    categorias = live.get("categories") or []
    categoria = (categorias[0] or {}).get("name", "?") if categorias else "?"
    inicio = live.get("start_time") or ""
    duracion = "?"
    if inicio:
        try:
            from datetime import datetime, timezone
            t0 = datetime.fromisoformat(inicio.replace("Z", "+00:00"))
            if t0.tzinfo is None:
                t0 = t0.replace(tzinfo=timezone.utc)
            mins = int((datetime.now(timezone.utc) - t0).total_seconds() // 60)
            duracion = f"{mins // 60}h {mins % 60:02d} min"
        except ValueError:
            duracion = inicio
    return (f"CAGeero (kick.com/cageero): LIVE NOW. Title: '{titulo}'. "
            f"Viewers: {viewers}. Category: {categoria}. Up for {duracion}. "
            f"Followers: {seguidores}.")


# ── Meta-herramienta: investigar ───────────────────────────────
# Para cuando Jass necesita saber ALGO antes de actuar (botones, atajos,
# datos) y no debe inventar. Busca, abre las mejores fuentes y devuelve
# evidencia cruda, sin rumores propios.

def investigar(tema: str) -> str:
    """Busca en la web, abre las 3 mejores fuentes y devuelve la evidencia.

    Cada fuente se abre AISLADA: si un sitio da 403, tarda o devuelve HTML
    roto, se anota como no disponible y la investigación sigue con las demás
    (antes, una sola fuente caída abortaba todo el informe).
    """
    tema = str(tema).strip()
    if not tema:
        return "Empty topic."
    resultados = buscar_web(tema, n=5)
    if resultados.startswith(("Search failed", "No results")):
        return resultados
    # Tomar las primeras 3 URLs reales de los resultados
    urls = re.findall(r"^\s*\d+\. .*\n\s*(https?://\S+)", resultados, re.M)
    bloques = [f"SEARCH RESULTS for '{tema}':\n{resultados}"]
    for i, url in enumerate(urls[:3], 1):
        try:
            fuente = _get_texto(url, max_chars=1500, timeout=15)
        except Exception as e:
            fuente = f"[source unavailable: {type(e).__name__}: {e}]"
        bloques.append(f"\n--- SOURCE {i}: {url} ---\n{fuente}")
    return _recortar_texto("\n".join(bloques), 5500, "investigation")


if __name__ == "__main__":
    # Auto-prueba rápida (sin red garantizada: solo búsqueda)
    print(buscar_web("malcolm todd musician", 3))
