# Predictive Context Module — v2 optimizada

> Evolución de `predictivecontextmodule_spec.txt` (Jarvis, 09/10/26).
> La v1 era un sketch: cadena de Markov + trigger a 0.85. Esta v2 arregla lo
> que la v1 no contemplaba y la hace implementable sin romper la regla de oro
> de Aaron: *nada se mueve en su pantalla sin permiso*.

## 1. Qué le faltaba a la v1 (y esto resuelve)

| Problema | Consecuencia real | Solución v2 |
| --- | --- | --- |
| Cold start | La matriz de Markov está vacía los primeros días → no predice nada | Priors por franja horaria + predicciones solo informativas las primeras 72 h |
| Sin dedupe | Abre VS Code 4 veces en la misma tarde | Hash de acción + TTL por sesión + cooldown por tipo de acción |
| Lo visible sin permiso | La clase de invasión que ya pasó (foco, música) | 3 niveles: **A automático**, **B sugerido**, **C prohibido** (ver §4) |
| Sin feedback | Nunca se sabía si una predicción fue útil | Tabla `predicciones` con ok/desperdicio → reajusta los pesos |
| Sin presupuesto | Un día de racha loca = 40 acciones | Máx 3 acciones/hora de nivel A; kill-switch `PCM_OFF` |
| Sin observabilidad | Decisión sin rastro = imposible de arreglar | Log de cada decisión con el porqué (§6) |
| Privacidad implícita | Todo local "por ahora" | Explícito: 100 % local, nada sale de la máquina |

## 2. Arquitectura

```
  ojear (foco + cwd)  →  DATOS (SQLite, WAL, 30 días)  →  predecir  →  decidir  →  actuar
        │                                                                    │
        └────────────── feedback (ok/desperdicio) ←──────────────────────────┘
```

- Nuevo módulo: `Jarvisv2/pcm.py` (skeleton en §7).
- DB: `Jarvisv2/datos/predictive.db`. Nada de inyectar lógica en `jarvis.py`:
  PCM se engancha en un hilo daemon y expone 5 métodos.
- Ciclo: `tick()` cada 300 s + `on_focus()` cuando cambia la ventana activa.
- Si el equipo está en batería: análisis cada 600 s y sin nivel A.

## 3. Modelo de predicción

Ya no es solo Markov. Score de cada candidato:

```
score = w_f·freq(prev→sig) + w_r·recencia(última vez vista) + w_h·prior(franja horaria)

  w_f = 0.5   # frecuencia normalizada de la transición
  w_r = 0.3   # decaimiento exponencial desde last_ts
  w_h = 0.2   # cuánto se usa esa app en esta hora del día
```

- **Cold start**: hasta juntar `PCM_MIN_PARES=50` pares, las predicciones son
  informativas (nivel B) y los priors vienen del perfil por franja horaria.
- **Feedback**: cuando la acción real coincide → `ok=1` y sube el peso; si el
  nivel A se ejecutó y nadie lo usó en `PCM_TTL_USO=600 s` → `desperdicio=1` y
  baja.
- **Poda**: pares anteriores a `PCM_RETENCION_DIAS=30` se borran en cada tick.

## 4. La puerta de seguridad (lo importante)

Toda predicción se clasifica antes de actuar:

| Nivel | Ejemplos | ¿Se ejecuta solo? | Requisitos |
| --- | --- | --- | --- |
| **A** | abrir una nota/archivo ya usado, arrancar el dev server local, pre-cargar una plantilla | Sí | app en reposo (>10 min sin INPUT), no gaming/fullscreen/vídeo, dedupe + cooldown 30 min + presupuesto 3/h, score ≥ 0.92 |
| **B** | abrir VS Code con un proyecto, preparar entorno | No — solo escribe la sugerencia en el log/buzón | score ≥ 0.85 |
| **C** | clic, teclado, enviar mensajes, instalar, gastar, borrar | **Nunca** | — |

**Regla "no molestar":** foco en juego, fullscreen, videollamada o película →
todas las acciones de nivel A se suspenden. Es la regla que salió de la
experiencia de su partida.

**Anti-duplicado de la v1:** antes de ejecutar, si la misma acción ya se
ejecutó en esta sesión de Jarvis y sigue dentro de su TTL, se descarta.

## 5. Config (todo en `config.py`, como el resto)

```python
# --- Predictive Context Module (ronda de optimización, ya en config.py) ---
PCM_ENABLED = True
PCM_INTERVALO = 300            # segundos entre análisis
PCM_INTERVALO_BATERIA = 600
PCM_PRESUPUESTO_HORA = 3       # máx acciones nivel A por hora
PCM_COOLDOWN_ACCION = 1800     # segundos sin repetir una acción
PCM_TTL_USO = 600              # "desperdicio" si no se usa en X s
PCM_UMBRAL_B = 0.85            # sugerencia
PCM_UMBRAL_A = 0.92            # acción automática
PCM_MIN_PARES = 50             # cold start
PCM_RETENCION_DIAS = 30
PCM_DB = BASE_DIR / "datos" / "predictive.db"
PCM_LOG = BASE_DIR / "datos" / "pcm.log"
```

Kill-switch manual: crear `pcm.off` en `Jarvisv2/` o `PCM_ENABLED=False`.

## 6. Observabilidad

Cada decisión deja una línea en `pcm.log`:

```
2026-10-09 08:12:03 | foco=Code | pred=abrir notas/proyecto.md | score=0.93 | nivel=A | ejecutada | presupuesto=1/3
2026-10-09 08:32:00 | foco=Code | pred=abrir notas/proyecto.md | score=0.93 | nivel=A | dedupe (ttl 1800s)
2026-10-09 09:10:00 | foco=Brave (pelicula) | nivel=A suprimida (no_molestar)
```

Métricas mensuales en la tabla `stats`: precisión, desperdicio, acciones/hora,
falsos positivos. Sirven para ajustar `w_f/w_r/w_h` y los umbrales — se miran
en `--tabla`, no de memoria.

## 7. Skeleton de `pcm.py` (para pegar y completar)

```python
"""Predictive Context Module — observa el flujo de trabajo y anticipa,
con una puerta de seguridad de tres niveles. Todo local."""
import sqlite3
import threading
import time
from pathlib import Path

from config import (PCM_DB, PCM_PRESUPUESTO_HORA, PCM_COOLDOWN_ACCION,
                    PCM_UMBRAL_A, PCM_UMBRAL_B, PCM_MIN_PARES, PCM_TTL_USO)


class Accion:  # dataclass
    pass       # (tipo, parametro, score, nivel)


class PCM:
    def __init__(self, cfg):
        self._db = sqlite3.connect(str(PCM_DB), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._lock = threading.Lock()
        self._presupuesto = []          # ts de acciones A en la última hora
        self._ultimas = {}              # tipo2 ts para cooldown
        self._sesion = set()            # acciones ya vistas este ciclo
        self._no_molestar = False

    # --- capa 1: observar ---
    def on_focus(self, ts, app, ventana=None, ruta=None, tipo="foco"):
        self._registrar(ts, app, ventana, ruta, tipo)
        self._no_molestar = self._detectar_no_molestar(app, ventana)
        self._podar_si_toca(ts)

    def tick(self, ts=None):
        contexto = self._contexto()
        for candidato, score in self._predecir(contexto):
            accion = self._decidir(candidato, score)
            if accion and accion.nivel == "A":
                self._ejecutar(accion)

    def _decidir(self, candidato, score):
        """Aplica umbrales, presupuesto, cooldown, dedupe y no_molestar."""
        if self._no_molestar:
            return Accion(...)          # nivel B o None
        if score < PCM_UMBRAL_B:
            return None
        # cooldown + dedupe + presupuesto aquí (ver §4)
        ...

    # --- capa 3: actuar — SOLO acciones seguras permitidas ---
    def _ejecutar(self, accion):
        if accion.tipo not in self._CATALOGO_SEGURO:
            return False                # nunca pasa del catálogo
        try:
            ...                         # delegar a herramientas/manos
            self._feedback(accion, ok=None, desperdicio=False)
            return True
        except Exception:
            return False

    def _feedback(self, accion, ok=None, desperdicio=None):
        """Actualiza la tabla predicciones y los pesos w_f/w_r."""
        ...
```