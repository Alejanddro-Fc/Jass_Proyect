# mem.py - Optimized memory for Jass v2.5
# Key points: hard entry limit, automatic deduplication, old summaries compacted as needed

import json
import hashlib
import os
import threading
import time
from pathlib import Path

from config import MEMORIA_FILE, MEMORIA_MAX_ENTRADAS, MEMORIA_CONTEXTO

# Ronda 34 (13/12/26): el Pensador y el hilo principal escriben a la vez, así
# que TODA operación sobre _entradas/_resumen y todo guardado pasan por un
# RLock (reentrante: _guardar se llama desde métodos que ya lo tienen).
_VENTANA_DEDUP = 10        # entradas recientes que se miran para agrupar repetidas


def _normalizar(texto: str) -> str:
    """Quita ruido para comparar frases (dedup)."""
    return " ".join(texto.lower().strip().split())


def _hash(texto: str) -> str:
    """Hash corto de una frase normalizada."""
    return hashlib.sha1(_normalizar(texto).encode()).hexdigest()[:12]


class Memoria:
    """
    Historial estructurado con:
      - Límite duro (memoria.json nunca crece más de MEMORIA_MAX_ENTRADAS)
      - Deduplicación: la misma orden 4 veces = 1 entrada, con contador
      - Entrada "resumen": cuando hay muchas entradas viejas, se condensan aquí
      - Guardado atómico: nunca corrompe el archivo si hay corte de luz
      - Seguro entre hilos: RLock en lectura, escritura, recorte y guardado
    """

    def __init__(self, ruta=None):
        self.ruta = Path(ruta) if ruta else MEMORIA_FILE
        self._lock = threading.RLock()
        self._entradas: list[dict] = []
        self._resumen: str = "Nothing remembered yet."
        # True si una entrada quedó en RAM pero no se pudo escribir al disco
        # (archivo ocupado por otro proceso): se reintenta en el próximo guardado.
        self._pendiente: bool = False
        self._cargar()

    # ── Persistencia atómica ──────────────────────────────────

    def _cargar(self):
        with self._lock:
            self._entradas = []
            if not self.ruta.exists():
                return
            try:
                data = json.loads(self.ruta.read_text(encoding="utf-8"))
                resumen = data.get("resumen", "Nothing remembered yet.")
                entradas = data.get("entradas", [])
                self._resumen = resumen if isinstance(resumen, str) else "Nothing remembered yet."
                # JSON manipulado a mano no debe romper el arranque.
                self._entradas = [e for e in entradas if isinstance(e, dict)] \
                    if isinstance(entradas, list) else []
            except (json.JSONDecodeError, KeyError, OSError):
                self._entradas = []
                self._resumen = "Nothing remembered yet."

    def _guardar(self):
        """Escribe a un archivo temporal y lo renombra (nunca corrompe).

        Ronda 33 (18/10/26): el nombre del temporal era fijo por PID
        (.tmp_memoria_<pid>.json). Con el Pensador corriendo en su propio
        hilo, él y el chat escribían A LA VEZ a memoria.json: los dos usaban
        el mismo temporal y el replace fallaba con WinError 32 en Windows,
        perdiendo la escritura en silencio. Ahora cada escritura usa un
        nombre único y hay reintentos si el destino está ocupado.

        Ronda 34 (13/12/26): todo el guardado (snapshot + escritura) ocurre
        bajo el RLock, así el JSON que se escribe es siempre un estado
        coherente y no dos hilos mezclados. Sigue lanzando PermissionError
        si el archivo no se deja reemplazar tras 5 intentos; para el uso
        interno existe _persistir(), que no pierde la entrada de RAM.
        """
        with self._lock:
            data = {
                "resumen": self._resumen,
                "entradas": self._entradas,
            }
            carpeta = self.ruta.parent
            carpeta.mkdir(parents=True, exist_ok=True)
            tmp = carpeta / (f".tmp_memoria_{os.getpid()}_"
                             f"{os.urandom(6).hex()}.json")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                           encoding="utf-8")
            for intento in range(5):
                try:
                    tmp.replace(self.ruta)  # Atómico en Windows (ntfs)
                    self._pendiente = False
                    return
                except PermissionError:
                    # El destino está abierto por otro hilo/proceso: esperar y
                    # reintentar en vez de perder la entrada.
                    time.sleep(0.05 * (intento + 1))
            try:
                tmp.unlink()
            except OSError:
                pass
            raise PermissionError(
                f"No pude escribir {self.ruta} tras 5 intentos (archivo ocupado).")

    def _persistir(self) -> bool:
        """Guardado tolerante para el uso interno (agregar/limpiar/compactar).

        Si el disco está ocupado, la entrada YA está en RAM y no se pierde la
        sesión: se marca _pendiente y se reintenta en el próximo guardado.
        Devuelve True si quedó escrito en disco.
        """
        try:
            self._guardar()
            return True
        except OSError as e:
            primera_vez = not self._pendiente
            self._pendiente = True
            if primera_vez:
                print(f"[memoria] no pude guardar en disco todavía ({e}); "
                      "la entrada sigue en RAM y se reintentará.")
            return False

    # ── Agregar (con dedup + límite) ───────────────────────────

    def agregar(self, rol: str, texto: str, accion: str = ""):
        """
        Agrega una entrada.

        Dedup: si el MISMO texto, con el MISMO rol y la MISMA acción aparece
        entre las últimas _VENTANA_DEDUP (10) entradas, solo sube el contador
        y actualiza ts. Exigir rol y acción evita fundir una frase repetida en
        otro contexto (p. ej. la misma palabra del usuario y del asistente).
        """
        texto = texto.strip()
        if not texto:
            return

        h = _hash(texto)
        with self._lock:
            for ent in reversed(self._entradas[-_VENTANA_DEDUP:]):
                if (ent.get("hash") == h and not ent.get("es_resumen")
                        and ent.get("rol") == rol
                        and (ent.get("accion") or "") == (accion or "")):
                    ent["contador"] = ent.get("contador", 1) + 1
                    ent["ts"] = time.time()
                    self._persistir()
                    return

            entrada = {
                "ts": time.time(),
                "rol": rol,
                "texto": texto,
                "hash": h,
                "contador": 1,
            }
            if accion:
                entrada["accion"] = accion

            self._entradas.append(entrada)
            self._recortar()
            self._persistir()

    def _recortar(self):
        """Mantiene el historial bajo el límite duro (llamado con el lock).

        Deja las 30 más recientes y condensa las viejas en el resumen. El
        recorte se limita también por si algún día MEMORIA_MAX_ENTRADAS es
        menor que 30 (antes, con 10, el recorte dejaba 11 y no respetaba el
        tope).
        """
        if len(self._entradas) <= MEMORIA_MAX_ENTRADAS:
            return
        recorte = min(30, max(1, MEMORIA_MAX_ENTRADAS))
        viejas = self._entradas[:-recorte]
        recientes = self._entradas[-recorte:]

        puntos = [e.get("texto", "")[:120] for e in viejas
                  if not e.get("es_resumen")]
        if puntos:
            previo = (
                f"{self._resumen}\n"
                if self._resumen and self._resumen != "Nothing remembered yet."
                else ""
            )
            items = "; ".join(puntos[-20:])
            self._resumen = f"{previo}Condensed history: {items}"[-2000:]

        self._entradas = recientes

    # ── Contexto para el cerebro ───────────────────────────────

    def contexto(self) -> str:
        """Devuelve texto listo para inyectar en el system prompt."""
        with self._lock:
            partes = []

            if self._resumen and self._resumen != "Nothing remembered yet.":
                partes.append(f"[PREVIOUS SUMMARY]: {self._resumen}")

            ultimas = self._entradas[-MEMORIA_CONTEXTO:]
            for e in ultimas:
                if e.get("es_resumen"):
                    continue
                rol = "You" if e.get("rol") == "assistant" else "Aaron"
                cnt = f" (x{e['contador']})" if e.get("contador", 1) > 1 else ""
                texto = e.get("texto", "")[:200]
                partes.append(f"{rol}{cnt}: {texto}")

            if not partes:
                return "[EMPTY MEMORY] No previous history."

            return "\n".join(partes)

    # ── Compactación (vía pública para jass.py) ────────────────

    def textos_viejos(self, dejar: int = 20, limite: int = 15) -> list[str]:
        """Frases antiguas (fuera de las últimas `dejar`) para que el cerebro
        las resuma. No modifica nada; jass.py ya no necesita tocar _entradas."""
        with self._lock:
            corte = self._entradas[:-dejar] if dejar > 0 else list(self._entradas)
            viejas = [e.get("texto", "")[:150] for e in corte
                      if not e.get("es_resumen")]
        return viejas[-limite:]

    def compactar_viejas(self, resumen_nuevo: str) -> None:
        """Añade el resumen del historial viejo y persiste (API pública).

        No borra entradas: el tope duro lo aplica agregar() vía _recortar().
        """
        resumen_nuevo = str(resumen_nuevo or "").strip()
        if not resumen_nuevo:
            return
        with self._lock:
            previo = (
                f"{self._resumen}\n"
                if self._resumen and self._resumen != "Nothing remembered yet."
                else ""
            )
            self._resumen = f"{previo}{resumen_nuevo}"[-2000:]
            self._persistir()

    def ultimas(self, n: int = 30, rol: str | None = None) -> list[dict]:
        """Copia de las últimas n entradas (opcionalmente solo de un rol).

        Devuelve copias: quien lo use no puede mutar el estado interno."""
        with self._lock:
            recientes = self._entradas[-n:] if n > 0 else []
            return [dict(e) for e in recientes
                    if rol is None or e.get("rol") == rol]

    # ── Utilidades ─────────────────────────────────────────────

    def buscar(self, consulta: str, k: int = 5) -> list[dict]:
        """Búsqueda simple por palabra clave en las entradas."""
        tokens = set(_normalizar(consulta).split())
        with self._lock:
            resultado = []
            for e in reversed(self._entradas):
                if e.get("es_resumen"):
                    continue
                palabras = set(_normalizar(e.get("texto", "")).split())
                score = len(tokens & palabras)
                if score > 0:
                    resultado.append((score, e))
            resultado.sort(key=lambda x: -x[0])
            return [dict(e) for _, e in resultado[:k]]

    def limpiar(self):
        """Clears the memory completely."""
        with self._lock:
            self._entradas = []
            self._resumen = "Nothing remembered yet."
            self._persistir()

    def __len__(self):
        with self._lock:
            return len(self._entradas)

    def __repr__(self):
        with self._lock:
            return (f"Memoria({len(self._entradas)} entries, "
                    f"summary: {len(self._resumen)} chars)")
