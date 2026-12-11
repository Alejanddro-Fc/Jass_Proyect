# Jarvis v1 — Asistente personal de Aaron

Versión 1 del asistente tipo Iron Man. Une todo lo que ya tenías en piezas
sueltas: cerebro, ojos, manos, voz, oídos y memoria — en **un solo loop**.

## Cómo iniciarlo

```powershell
cd 'C:\Users\aaron\Desktop\Carpetas\Proyectos.py\Jarvisv1'
..\env\Scripts\python.exe jarvis.py            # modo voz + teclado
..\env\Scripts\python.exe jarvis.py --texto    # solo teclado (sin micrófono)
```

- Escribe `salir` (o dilo) para terminar.
- Si no hay micrófono o no te entiende, cae automáticamente al teclado.

## Qué puede hacerW

| Dices… | Qué hace |
| --- | --- |
| "abre brave" / "cierra spotify" | Abre/cierra apps del catálogo (config.py) |
| "abre X y luego de unos segundos ciérralo" | **Secuencias**: ejecuta varias acciones en orden con esperas |
| "escribe {texto}" | Teclea en la ventana enfocada |
| "presiona ctrl+s" | Pulsa teclas o combos |
| "ver pantalla…" | Captura la pantalla y la describe con IA |
| "ejecuta {comando}" | Corre un comando de PowerShell real |
| Cualquier otra cosa | Conversa (y recuerda lo hablado) |

## Arquitectura

| Módulo | Función |
| --- | --- |
| `jarvis.py` | El bucle principal: escucha → piensa con memoria → decide → ejecuta → guarda |
| `cerebro.py` | LLM Gemini (texto + visión) vía API — tu CPU no paga nada |
| `memoria.py` | Historial con dedup, límite duro y resumen automático |
| `manos.py` | Abrir/cerrar apps, teclado, PowerShell |
| `ojos.py` | Captura rápida con mss, reducida y comprimida |
| `oidos.py` | Micrófono → texto (sounddevice + Google STT gratis) |
| `voz.py` | TTS edge-tts **en-GB-RyanNeural** (británica estilo JARVIS) + opción DashScope + pygame |
| `herramientas.py` | Catálogo de herramientas que el cerebro puede elegir (incluye `esperar` para secuencias) |
| `config.py` | Toda la configuración central |

## Seguridad

- Las API keys viven en **`.env`** (no en el código). No compartas ese archivo.
- `.env`, `tmp_audio/` y `memoria.json` están en `.gitignore`.

## Estado: ✅ TODO FUNCIONANDO (verificado 18/09/26)

- Cerebro texto + visión: probado
- Voz **en-GB-RyanNeural** (edge-tts) → pygame: probada (18/09/26, elegida por Aaron)
- Jarvis **habla en inglés** (estilo JARVIS real): saludo, acciones y despedida en inglés
- Secuencias con `esperar`: probadas ("open X, wait, close X" → Opened/Waited/Closed)
- Oídos (hardware + reconocimiento Google): probado
- Manos + 6 herramientas: probadas
- Loop completo (abrir/cerrar/ver pantalla/conversar): probado
- Bug de codificación cp1252 en PowerShell: corregido
- Bug de varios JSON en una respuesta: corregido

## Voz: cómo cambiarla

- `VOZ_NOMBRE` en `config.py` — actual: `en-GB-RyanNeural` (británica, estilo JARVIS).
- `VOZ_MOTOR`: `"edge"` (gratis) o `"dashscope"` (Qwen3-TTS, paga; key en `.env`).
- Jarvis responde en inglés porque el system prompt (jarvis.py) lo ordena.

## Pendiente (opcional)

- [x] Keys rotadas (18/09/26) y movidas a .env; el proyecto original Proyectos/ se eliminó — ver nota de seguridad del vault
- [ ] Si renuevas OpenRouter, ponerla en `.env` y cambiar `LLM_BASE_URL/LLM_MODELO` en `config.py`