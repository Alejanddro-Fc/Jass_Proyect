"""Supervisor for Jass (restarts on crash, logs tracebacks to errores_jass.log)."""

import os
import subprocess
import sys
import time
import traceback

RAIZ = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(RAIZ, "errores_jass.log")
PAUSA_REINICIO = 5.0
MAX_REINICIOS_SEGUIDOS = 5


def _anotar_en_memoria(mensaje: str) -> None:
    """Deja el fallo en la memoria de Jass (instancia propia)."""
    try:
        sys.path.insert(0, RAIZ)
        import mem
        m = mem.Memoria()
        m.agregar("system", mensaje, accion="supervisor")
    except Exception:
        pass  # la memoria es un lujo; el log ya está escrito


def _registrar_crash(comando: list, exc: BaseException) -> str:
    detalle = (f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n"
               f"comando: {' '.join(comando)}\n"
               f"{''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))}")
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(detalle)
    _anotar_en_memoria(
        f"Jass se cayó y el supervisor lo reinició. Error: {exc}. "
        f"Traceback completo en {LOG}."
    )
    return detalle


def _registrar_salida(code: int) -> None:
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n"
                f"el proceso terminó con código {code}\n")
    if code != 0:
        _anotar_en_memoria(f"Jass terminó con código {code} (ver {LOG}).")


def main() -> int:
    argumentos = list(sys.argv[1:])
    max_reinicios = MAX_REINICIOS_SEGUIDOS
    # Parsear --max-reinicios (soporta --max-reinicios 5 o --max-reinicios=5)
    i = 0
    while i < len(argumentos):
        arg = argumentos[i]
        if arg == "--max-reinicios":
            if i + 1 >= len(argumentos):
                print("[Server] Error: --max-reinicios requires a number.", file=sys.stderr)
                return 1
            try:
                max_reinicios = int(argumentos[i + 1])
            except ValueError:
                print(f"[Server] Error: --max-reinicios must be an integer, got '{argumentos[i + 1]}'", file=sys.stderr)
                return 1
            if max_reinicios < 0:
                max_reinicios = 0
            del argumentos[i:i + 2]
            continue
        if arg.startswith("--max-reinicios="):
            try:
                max_reinicios = int(arg.split("=", 1)[1])
            except ValueError:
                print("[Server] Error: invalid value in --max-reinicios=...", file=sys.stderr)
                return 1
            if max_reinicios < 0:
                max_reinicios = 0
            del argumentos[i]
            continue
        i += 1

    comando = [sys.executable, os.path.join(RAIZ, "jass.py")] + argumentos
    print(f"[Server] Starting: {' '.join(comando)}")
    reinicios = 0
    umbral_estable = 60.0  # si corrió >= 60s, resetear contador de caídas seguidas

    while True:
        t0 = time.time()
        try:
            proceso = subprocess.run(comando, cwd=RAIZ)
        except KeyboardInterrupt:
            print("\n[Server] Interrupted by the boss.")
            return 0
        except Exception as e:
            reinicios += 1
            print(f"[Server] Could not start Jass: {e}")
            _registrar_crash(comando, e)
            if reinicios > max_reinicios:
                print(f"[Server] {max_reinicios} consecutive restarts without "
                      f"success — stopping. Check {LOG}.")
                return 1
            time.sleep(PAUSA_REINICIO)
            continue

        duracion = time.time() - t0
        if proceso.returncode == 0:
            print("[Server] Jass exited cleanly.")
            return 0
        # Si estuvo estable un tiempo, no cuenta como "racha" de caídas
        if duracion >= umbral_estable:
            reinicios = 0
        reinicios += 1
        print(f"[Server] Jass died with code {proceso.returncode}. "
              f"Traceback in {LOG}")
        _registrar_salida(proceso.returncode)
        if reinicios > max_reinicios:
            print(f"[Server] {max_reinicios} consecutive crashes — stopping. "
                  f"Check {LOG}.")
            return 1
        time.sleep(PAUSA_REINICIO)


if __name__ == "__main__":
    raise SystemExit(main())
