# bridge.py - Ronda 21 (25/09/26): el PUENTE. Copilot siempre despierto.
#
# La pregunta de Aaron: "¿no puedes trabajar con él EN VIVO de esa manera?"
# Respuesta: el mentor (mentor.py) ya vivía en vivo, pero dentro del proceso de
# Jarvis: si Jarvis está parado, no hay quien pregunte. El PUENTE es un proceso
# aparte que se queda escuchando en localhost y responde a cualquier consulta
# por HTTP al instante, sin importar quién pregunta ni si Jarvis está vivo.
#
# Uso:  python bridge.py            (dejarlo corriendo en su propia ventana)
# Para: cualquier programa, Included Jarvis, que sepa el token, hace un POST
#       a http://127.0.0.1:8770/consulta y recibe la respuesta en segundos.
#
# Seguridad: solo escucha en 127.0.0.1 (nunca en la red) y exige un token, para
# que una web o un programa cualquiera no pueda pedirle cosas a tu asistente.
#
# Lo que puede hacer el puente, además de responder: si la respuesta incluye
# "ejecutar", el puente corre esa herramienta de la lista blanca y devuelve el
# resultado, o sea que puede RESOLVER el problema, no solo conseguirlo.

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config
import mentor

# Lista blanca: lo que el puente se permite ejecutar si la respuesta lo pide.
# Son las mismas herramientas que Jarvis ya tiene (mismo nivel de confianza).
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
    """Un solo Cerebro para todo el puente (crearlo cuesta una llamada)."""
    _c = None

    @classmethod
    def get(cls):
        if cls._c is None:
            import cerebro as cer
            cls._c = cer.Cerebro()
            _log("cerebro cargado (LLM listo)")
        return cls._c


def responder(cerebro, payload: dict) -> dict:
    """Responde una consulta del puente. Función pura (fácil de testear):
    payload = {orden, herramienta, argumento, error, veredicto, ya_probados}"""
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

    # Ronda 21: el puente ES el mentor aquí; si no lo marcamos, consultantse
    # llama a sí mismo por HTTP en bucle (bug encontrado en vivo: 106 s y el
    # log repitiendo la misma consulta).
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
            import herramientas as herr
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
    server_version = "PuenteCopilot/1.0"
    # Ronda 21: sin esto, cada conexión abortada (el cliente se cansa de
    # esperar y se va) deja un hilo del servidor colgado en readline. En vivo
    # se acumulaban miles de sockets en CloseWait y quedaban hilos zombis.
    timeout = 20

    def log_message(self, fmt, *args):   # silencio: [_log] ya lo registra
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
            # Ronda 21: latencia pura, SIN LLM. Sirve de diagnóstico: si /ping
            # responde y /consulta no, el problema es el LLM, no el socket.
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
    # Ronda 21: en Windows, allow_reuse_address deja que DOS procesos se
    # enganchen al mismo puerto, y entonces las consultas se reparten entre
    # dos puentes (o se cuelgan sin que se sepa cuál). Lo vi en vivo: 5
    # consultas idénticas en 2 segundos. Un solo puente, siempre.
    allow_reuse_address = False
    daemon_threads = True


def _ya_hay_puente() -> bool:
    """Ronda 21: ¿hay YA un puente escuchando? Lo encontré en vivo: el venv de
    Windows lanza el intérprete como proceso hijo, y los dos acababan
    xvisegando por el mismo puerto (SO_REUSEADDR lo permite), así que cada
    consulta se ejecutaba varias veces. Ahora el segundo puente se niega a
    arrancar en vez de duplicar al primero."""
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
