"""Ronda 22 — Supervisor de Jarvis.

POR QUÉ EXISTE
--------------
El 28/09/26 Jarvis murió en silencio a las 17:10:01. La última entrada en
memoria.json fue "Cambié de método: ejecutar_python falló, uso presionar en su
lugar" y nada más: no hay entrada de error, no hay traceback, el proceso ya no
existía. La causa fue que el bloque de ejecución de jarvis.py (las 200 líneas
que ejecutan las herramientas) está FUERA de cualquier try/except — el único
try protege al "cerebro" (pensar). Cualquier excepción en una herramienta, en
la captura de pantalla o en la voz tumba el proceso entero, y el traceback se
imprime en una ventana minimizada que nadie ve.

QUÉ HACE
--------
- Ejecuta jarvis.py como hijo.
- Si el hijo muere por una excepción, guarda el traceback REAL en
  errores_jarvis.log y lo anota en memoria.json.
- Lo reinicia tras una pausa corta (con tope de reinicios seguidos para no
  entrar en bucle si el fallo es de arranque).
- Si el hijo termina limpio, el supervisor también termina.

USO
---
    python supervisor.py                # texto (recomendado)
    python supervisor.py --voz          # con voz
    python supervisor.py --max-reinicios 5
"""

import os
import subprocess
import sys
import time
import traceback

RAIZ = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(RAIZ, "errores_jarvis.log")
PAUSA_REINICIO = 5.0
MAX_REINICIOS_SEGUIDOS = 5


def _anotar_en_memoria(mensaje: str) -> None:
    """Deja el fallo en la memoria de Jarvis, no solo en un log de texto."""
    try:
        sys.path.insert(0, RAIZ)
        import memoria
        memoria.agregar("assistant", mensaje, accion="crash de Jarvis")
    except Exception:
        pass  # la memoria es un lujo; el log ya está escrito


def _registrar_crash(comando: list, exc: BaseException) -> str:
    detalle = (f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n"
               f"comando: {' '.join(comando)}\n"
               f"{''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))}")
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(detalle)
    _anotar_en_memoria(
        f"Jarvis se cayó y el supervisor lo reinició. Error: {exc}. "
        f"Traceback completo en {LOG}."
    )
    return detalle


def _registrar_salida(code: int) -> None:
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n"
                f"el proceso terminó con código {code}\n")
    if code != 0:
        _anotar_en_memoria(f"Jarvis terminó con código {code} (ver {LOG}).")


def main() -> int:
    argumentos = sys.argv[1:]
    max_reinicios = MAX_REINICIOS_SEGUIDOS
    if "--max-reinicios" in argumentos:
        i = argumentos.index("--max-reinicios")
        max_reinicios = int(argumentos[i + 1])
        del argumentos[i:i + 2]

    comando = [sys.executable, os.path.join(RAIZ, "jarvis.py")] + argumentos
    print(f"[supervisor] arrancando: {' '.join(comando)}")
    reinicios = 0

    while True:
        try:
            proceso = subprocess.run(comando, cwd=RAIZ)
        except KeyboardInterrupt:
            print("\n[supervisor] interrumpido por el jefe.")
            return 0
        except Exception as e:          # p.ej. el hijo ni siquiera arranca
            reinicios += 1
            print(f"[supervisor] no pude arrancar a Jarvis: {e}")
            _registrar_crash(comando, e)
            if reinicios > max_reinicios:
                print(f"[supervisor] {max_reinicios} reinicios seguidos sin "
                      f"éxito — paro. Revisa {LOG}.")
                return 1
            time.sleep(PAUSA_REINICIO)
            continue

        if proceso.returncode == 0:
            print("[supervisor] Jarvis terminó bien.")
            return 0

        reinicios += 1
        print(f"[supervisor] Jarvis murió con código {proceso.returncode}. "
              f"Traceback en {LOG}")
        _registrar_salida(proceso.returncode)
        if reinicios > max_reinicios:
            print(f"[supervisor] {max_reinicios} caídas seguidas — paro. "
                  f"Revisa {LOG}.")
            return 1
        time.sleep(PAUSA_REINICIO)


if __name__ == "__main__":
    raise SystemExit(main())
