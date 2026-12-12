# funciones.py - El conocimiento e internet de Jarvis (ronda 9, 19/09/26)
# Le da a Jarvis las capacidades de información que antes solo tenía Copilot:
#   - buscar_web (DuckDuckGo, sin API key)
#   - leer_url (descargar y extraer texto legible de una página)
#   - youtube_transcript (transcripción de videos de YouTube)
#   - leer_x (texto de un tuit vía fxtwitter, sin API)
#   - leer_pdf (texto de un PDF local)
#   - cageero_live (estado en tiempo real del stream de CAGeero)
#   - investigar (meta-herramienta: busca y resume lo esencial de un tema)
#
# REGLA de oro: ninguna de estas funciones inventa nada. Si la red falla,
# devuelven el error tal cual para que el cerebro lo reporte con honestidad.

import json
import re
import time
import urllib.request
from pathlib import Path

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
    """Descarga una URL y la convierte en texto plano legible (bs4)."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                               "AppleWebKit/537.36 (KHTML, like Gecko) "
                               "Chrome/126.0 Safari/537.36"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    from bs4 import BeautifulSoup
    sopa = BeautifulSoup(html, "html.parser")
    titulo = (sopa.title.get_text(strip=True) if sopa.title else "") or url
    for tag in sopa(["script", "style", "nav", "footer", "aside", "form"]):
        tag.decompose()
    parrafos = []
    for p in sopa.find_all(["h1", "h2", "h3", "p", "li"]):
        t = p.get_text(" ", strip=True)
        if len(t) > 25:
            parrafos.append(t)
    cuerpo = "\n".join(parrafos)
    return f"{titulo}\n\n{cuerpo}"[:max_chars]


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

def youtube_transcript(url: str) -> str:
    """Extrae la transcripción de un video de YouTube (texto del video)."""
    url = str(url).strip().strip('"').strip("'")
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([\w-]{11})", url)
    if not m:
        return "That doesn't look like a YouTube URL."
    video_id = m.group(1)
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        lista = YouTubeTranscriptApi.list_transcripts(video_id)
        ts = lista.find_transcript([])
        trozos = ts.fetch()
        texto = " ".join(t["text"] for t in trozos)
        titulo = f"(video {video_id})"
        try:
            # Título real vía oEmbed (gratis, sin key)
            with urllib.request.urlopen(
                f"https://www.youtube.com/oembed?url=https://youtu.be/{video_id}"
                "&format=json", timeout=10,
            ) as r:
                titulo = json.loads(r.read().decode("utf-8")).get("title", titulo)
        except Exception:
            pass
        return f"Transcript of '{titulo}':\n{texto}"[:6000]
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
        with urllib.request.urlopen(
            f"https://api.fxtwitter.com/status/{tuit_id}", timeout=15,
        ) as r:
            datos = json.loads(r.read().decode("utf-8"))
        if not datos.get("code") == 200:
            return f"Couldn't fetch tweet: {datos.get('message', 'unknown error')}"
        tuit = datos.get("tweet", {})
        autor = (tuit.get("author", {}) or {}).get("name", "?")
        handle = (tuit.get("author", {}) or {}).get("screen_name", "?")
        texto = tuit.get("text", "")
        likes = tuit.get("likes", "?")
        retweets = tuit.get("retweets", "?")
        if tuit.get("media", {}).get("all"):
            texto += f"\n[contiene {len(tuit['media']['all'])} imagen(es)/adjunto(s)]"
        return (f"@{handle} ({autor}) · ♥{likes} 🔁{retweets}\n{texto}")[:4000]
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
        partes = []
        for pag in paginas[:6]:
            partes.append(pag.extract_text() or "")
        texto = "\n\n".join(partes)
        return (f"PDF '{p.name}' — {len(paginas)} páginas:\n{texto}")[:6000]
    except Exception as e:
        return f"Couldn't read PDF: {e}"


# ── CAGeero (Kick) ─────────────────────────────────────────────

def cageero_live() -> str:
    """Estado en tiempo real del stream de CAGeero en Kick."""
    try:
        req = urllib.request.Request(
            "https://kick.com/api/v2/channels/cageero",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            canal = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return f"Error querying Kick API: {e}"
    live = canal.get("livestream") or {}
    en_vivo = bool(live.get("is_live"))
    seguidores = canal.get("followers_count", "?")
    if not en_vivo:
        return (f"CAGeero (kick.com/cageero): OFFLINE right now. "
                f"Followers: {seguidores}.")
    titulo = live.get("session_title") or "(no title)"
    viewers = live.get("viewer_count", "?")
    categoria = (live.get("categories") or [{}])[0].get("name", "?")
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
# Para cuando Jarvis necesita saber ALGO antes de actuar (botones, atajos,
# datos) y no debe inventar. Busca, abre las mejores fuentes y devuelve
# evidencia cruda, sin rumores propios.

def investigar(tema: str) -> str:
    """Busca en la web, abre las 3 mejores fuentes y devuelve la evidencia."""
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
        bloques.append(f"\n--- SOURCE {i}: {url} ---\n"
                       + _get_texto(url, max_chars=1500, timeout=15))
    return "\n".join(bloques)[:5500]


if __name__ == "__main__":
    # Auto-prueba rápida (sin red garantizada: solo búsqueda)
    print(buscar_web("malcolm todd musician", 3))