# bridge.py - Bridge: always-on assistant endpoint (HTTP).
#
# A separate process listens on localhost and answers queries over HTTP,
# even if Jass is not running.
#
# Usage: python bridge.py (run in its own window)
# Any client with the token can POST to http://127.0.0.1:8770/consulta.
#
# Security: listens only on 127.0.0.1 and requires a token.
#
# Besides answering, if the response requests execution, the bridge may run
# a whitelisted tool and return the result.

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config
from Tools import mentor

# Whitelist: tools the bridge may execute if a response requests it.
HERRAMIENTAS_EJECUTABLES = {
    "consultar_notas", "guardar_nota", "consultar_scripts", "ver_ventanas",
    "ejecutar_python", "guardar_archivo", "buscar_web", "leer_url",
    "leer_x", "leer_pdf", "youtube_transcript", "esperar",
}


def _log(mensaje: str) -> None:
    linea = f"{time.strftime('%H:%M:%S')} {mensaje}"
    print(linea, flush=True)
    try:
        with open(config.PUENTE_LOG, "a", encoding="utf-8") as f:
            f.write(linea + "\n")
    except OSError:
        pass


class _CerebroCache:
    """Single Cerebro instance for the bridge."""
    _c = None

    @classmethod
    def get(cls):
        if cls._c is None:
            import brn as cer
            cls._c = cer.Cerebro()
            _log("cerebro cargado (LLM listo)")
        return cls._c


def responder(cerebro, payload: dict) -> dict:
    """Handle a bridge query. payload = {orden, herramienta, argumento, error, veredicto, ya_probados}"""
    orden = str(payload.get("orden", ""))
    herramienta = str(payload.get("herramienta", ""))
    argumento = str(payload.get("argumento", ""))
    error = str(payload.get("error", ""))
    veredicto = str(payload.get("veredicto", "") or "UNKNOWN")
    ya = {tuple(x) if isinstance(x, (list, tuple)) else x
          for x in (payload.get("ya_probados") or [])}
    if not isinstance(ya, set):
        ya = set()
    ya = {x for x in ya if isinstance(x, tuple) and len(x) == 2}

    _log(f"consulta: orden={orden[:60]!r} fallo={herramienta}({argumento[:30]}) "
         f"error={error[:60]!r}")

    mentor.SOY_PUENTE = True
    try:
        sol = mentor.consultar(cerebro, orden, herramienta, argumento, error,
                               veredicto, ya)
    finally:
        mentor.SOY_PUENTE = False

    salida = {"ok": True, "atendido_por": "puente",
              "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}

    if not sol:
        salida.update({"solucion": None,
                       "motivo": "el puente tampoco encontró salida; escala al buzón"})
        _log("  -> sin solución (el mentor local tampoco pudo)")
        return salida

    salida["solucion"] = {"herramienta": sol["herramienta"],
                          "argumento": sol["argumento"],
                          "motivo": sol.get("motivo", "")}
    _log(f"  -> solución: {sol['herramienta']}({sol['argumento'][:40]})")

    # Si el mentor pidió ejecutar algo (y está en la lista blanca), lo hacemos.
    if payload.get("autorizado") and sol.get("ejecutar"):
        acc = sol["ejecutar"]
        nombre = str(acc.get("herramienta", ""))
        if nombre in HERRAMIENTAS_EJECUTABLES:
            import tools as herr
            try:
                _, fn = herr.construir_herramientas()[nombre]
                salida["ejecutado"] = str(fn(str(acc.get("argumento", ""))))[:400]
                _log(f"  -> ejecutado {nombre}")
            except Exception as e:
                salida["ejecutado"] = f"Error al ejecutar {nombre}: {e}"
        else:
            salida["ejecutado"] = f"{nombre} no está en la lista blanca; no ejecutado"
    return salida


class Handler(BaseHTTPRequestHandler):
    server_version = "BridgeCopilot/1.0"
    timeout = 20

    def log_message(self, fmt, *args):  # logging handled by _log
        pass

    def _json(self, codigo: int, obj: dict) -> None:
        datos = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        if urlparse(self.path).path == "/estado":
            self._json(200, {"ok": True, "servicio": "puente Copilot",
                             "escuchando": f"{config.PUENTE_HOST}:{config.PUENTE_PUERTO}",
                             "llaves": bool(config.LLM_API_KEY)})
        else:
            self._json(404, {"ok": False, "error": "ruta no conocida"})

    def do_POST(self):
        ruta = urlparse(self.path).path
        if ruta == "/ping":
            # Diagnostic ping without LLM.
            if self.headers.get("X-Puente-Token") != config.PUENTE_TOKEN:
                return self._json(403, {"ok": False, "error": "token incorrecto"})
            return self._json(200, {"ok": True, "pong": True,
                                    "timestamp": time.strftime("%H:%M:%S")})
        if ruta != "/consulta":
            return self._json(404, {"ok": False, "error": "ruta no conocida"})
        if self.headers.get("X-Puente-Token") != config.PUENTE_TOKEN:
            _log("PETICIÓN RECHAZADA: token incorrecto")
            return self._json(403, {"ok": False, "error": "token incorrecto"})
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(largo) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._json(400, {"ok": False, "error": "JSON inválido"})
        try:
            self._json(200, responder(_CerebroCache.get(), payload))
        except Exception as e:
            _log(f"ERROR interno: {e}")
            self._json(500, {"ok": False, "error": str(e)})


class _Servidor(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True


def _ya_hay_puente() -> bool:
    """Return True if a bridge is already listening on the configured host/port."""
    import urllib.request
    try:
        with urllib.request.urlopen(
                f"http://{config.PUENTE_HOST}:{config.PUENTE_PUERTO}/estado",
                timeout=3) as r:
            d = json.loads(r.read().decode("utf-8"))
        return bool(d.get("ok"))
    except Exception:
        return False


def main():
    if _ya_hay_puente():
        print(f"[puente] YA HAY un puente vivo en "
              f"{config.PUENTE_HOST}:{config.PUENTE_PUERTO}. "
              f"Nada que hacer (no se arranca un segundo).")
        raise SystemExit(0)
    try:
        srv = _Servidor((config.PUENTE_HOST, config.PUENTE_PUERTO), Handler)
    except OSError as e:
        print(f"[puente] NO PUDO ARRANCAR en {config.PUENTE_PUERTO}: {e}")
        print("[puente] ¿Ya hay otro puente corriendo? Ciérralo o cambia "
              "PUENTE_PUERTO en config.py.")
        raise SystemExit(1)
    _log(f"=== PUENTE Copilot escuchando en {config.PUENTE_HOST}:{config.PUENTE_PUERTO} ===")
    _log(f"    (token {'configurado' if config.PUENTE_TOKEN else 'VACÍO — no accesible'})")
    if not config.LLM_API_KEY:
        _log("    AVISO: no hay LLM_API_KEY en .env; el puente solo podrá explicar, sin LLM")
    _log("    Ctrl+C para apagar.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        _log("Puente apagado.")


if __name__ == "__main__":
    main()
