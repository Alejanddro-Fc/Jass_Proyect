# mem.py - Optimized memory for Jass v2.5
# Key points: hard entry limit, automatic deduplication, old summaries compacted as needed

import json
import hashlib
import time
import tempfile
import os
from pathlib import Path
from config import MEMORIA_FILE, MEMORIA_MAX_ENTRADAS, MEMORIA_CONTEXTO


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
    """

    def __init__(self, ruta=None):
        self.ruta = Path(ruta) if ruta else MEMORIA_FILE
        self._entradas: list[dict] = []
        self._resumen: str = "Nothing remembered yet."
        self._cargar()

    # ── Persistencia atómica ──────────────────────────────────

    def _cargar(self):
        if not self.ruta.exists():
            self._entradas = []
            return
        try:
            data = json.loads(self.ruta.read_text(encoding="utf-8"))
            self._resumen = data.get("resumen", "Nothing remembered yet.")
            self._entradas = data.get("entradas", [])
        except (json.JSONDecodeError, KeyError):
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
        """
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

    # ── Agregar (con dedup + límite) ───────────────────────────

    def agregar(self, rol: str, texto: str, accion: str = ""):
        """
        Agrega una entrada.
        Si la frase es igual a una de las últimas 5 → solo sube el contador.
        """
        texto = texto.strip()
        if not texto:
            return

        h = _hash(texto)

        # Dedup: buscar en las últimas entradas
        for ent in reversed(self._entradas[-10:]):
            if ent.get("hash") == h and not ent.get("es_resumen"):
                ent["contador"] = ent.get("contador", 1) + 1
                ent["ts"] = time.time()
                self._guardar()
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

        # Recortar si excede el límite: guarda las N más recientes + resumen
        if len(self._entradas) > MEMORIA_MAX_ENTRADAS:
            recorte = 30  # cuántas dejar como "historial reciente"
            viejas = self._entradas[:-recorte]
            recientes = self._entradas[-recorte:]

            # Condensar las viejas en un resumen textual
            puntos = []
            for e in viejas:
                txt = e.get("texto", "")
                if e.get("es_resumen"):
                    continue
                puntos.append(txt[:120])

            if puntos:
                resumen_previo = (
                    f"{self._resumen}\n"
                    if self._resumen and self._resumen != "Nothing remembered yet."
                    else ""
                )
                items = "; ".join(puntos[-20:])
                self._resumen = f"{resumen_previo}Condensed history: {items}"[-2000:]

            self._entradas = recientes

        self._guardar()

    # ── Contexto para el cerebro ───────────────────────────────

    def contexto(self) -> str:
        """Devuelve texto listo para inyectar en el system prompt."""
        partes = []

        if self._resumen and self._resumen != "Nothing remembered yet.":
            partes.append(f"[PREVIOUS SUMMARY]: {self._resumen}")

        ultimas = self._entradas[-MEMORIA_CONTEXTO:]
        for e in ultimas:
            if e.get("es_resumen"):
                continue
            rol = "You" if e["rol"] == "assistant" else "Aaron"
            cnt = f" (x{e['contador']})" if e.get("contador", 1) > 1 else ""
            texto = e["texto"][:200]
            partes.append(f"{rol}{cnt}: {texto}")

        if not partes:
            return "[EMPTY MEMORY] No previous history."

        return "\n".join(partes)

    # ── Utilidades ─────────────────────────────────────────────

    def buscar(self, consulta: str, k: int = 5) -> list[dict]:
        """Búsqueda simple por palabra clave en las entradas."""
        tokens = set(_normalizar(consulta).split())
        resultado = []
        for e in reversed(self._entradas):
            if e.get("es_resumen"):
                continue
            palabras = set(_normalizar(e["texto"]).split())
            score = len(tokens & palabras)
            if score > 0:
                resultado.append((score, e))
        resultado.sort(key=lambda x: -x[0])
        return [e for _, e in resultado[:k]]

    def limpiar(self):
        """Clears the memory completely."""
        self._entradas = []
        self._resumen = "Nothing remembered yet."
        self._guardar()

    def __len__(self):
        return len(self._entradas)

    def __repr__(self):
        return f"Memoria({len(self._entradas)} entries, summary: {len(self._resumen)} chars)"