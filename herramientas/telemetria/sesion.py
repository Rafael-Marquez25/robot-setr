"""Guarda cada sesión en disco: mensajes en bruto (.jsonl) y vueltas (.csv)."""

import csv
import fcntl
import json
import os
import time
from datetime import datetime
from pathlib import Path

from vueltas import EN_CURSO, Monitor, Perdida, Vuelta

CARPETA = Path(__file__).resolve().parent / "sesiones"
CAMPOS = ["equipo", "nombre", "vuelta", "hora", "etiqueta", "estado", "motivo", "tiempo_ms", "perdidas",
          "segundos_sin_linea", "peor_perdida_s", "distancia_cm", "linea_visible", "pings", "parcial"]


class Sesion:
    def __init__(self, nombre: str, carpeta: Path = CARPETA):
        self.nombre = nombre
        self.mensajes = carpeta / f"{nombre}.jsonl"
        self.csv = carpeta / f"{nombre}.csv"
        self._ultimas_filas: list[dict] = []

    def bloquear(self) -> bool:
        """Reserva la sesión hasta salir. False si otra ventana ya la tiene abierta."""
        self.mensajes.parent.mkdir(parents=True, exist_ok=True)
        self._bloqueo = self.mensajes.open("a")  # Abierto mientras dure el programa
        try:
            fcntl.flock(self._bloqueo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def guardar_mensaje(self, hora: str, equipo: str, texto: str, errores: list[str]) -> None:
        self.mensajes.parent.mkdir(parents=True, exist_ok=True)
        with self.mensajes.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"hora": hora, "equipo": equipo, "mensaje": texto,
                                "errores": errores},
                               ensure_ascii=False) + "\n")

    def guardar_vueltas(self, equipos: dict[str, Monitor]) -> None:
        """Reescribe el CSV si algo cambió (una vuelta puede corregirse después)."""
        filas = [{"equipo": equipo, "nombre": m.nombre, **_fila(v)}
                 for equipo, m in equipos.items() for v in m.vueltas if v.estado != EN_CURSO]
        if filas == self._ultimas_filas:
            return
        self.csv.parent.mkdir(parents=True, exist_ok=True)
        temporal = self.csv.with_suffix(".tmp")
        with temporal.open("w", newline="", encoding="utf-8") as f:
            escritor = csv.DictWriter(f, CAMPOS)
            escritor.writeheader()
            escritor.writerows(filas)
        os.replace(temporal, self.csv)
        self._ultimas_filas = filas


def _numero(valor: float | None) -> str:
    """Sin ".0", para que reabrir una sesión no cambie lo guardado."""
    return "" if valor is None else f"{valor:g}"


def _fila(v: Vuelta) -> dict:
    return {
        "vuelta": v.numero, "hora": v.hora, "etiqueta": v.etiqueta, "estado": v.estado,
        "motivo": v.motivo, "tiempo_ms": v.tiempo_ms, "perdidas": len(v.perdidas),
        "segundos_sin_linea": round(v.segundos_sin_linea(v.fin), 2),
        "peor_perdida_s": round(max((p.duracion(v.fin) for p in v.perdidas), default=0), 2),
        "distancia_cm": _numero(v.distancia), "linea_visible": _numero(v.linea_visible),
        "pings": v.pings, "parcial": int(v.parcial),
    }


def leer_sesion(ruta: Path) -> dict[str, Monitor]:
    """Recupera las vueltas de un CSV para seguir con ellas."""
    # `inicio` y `fin` van en reloj monótono: se trasladan desde la hora guardada.
    ahora = time.monotonic()
    desfase = ahora - datetime.now().timestamp()
    equipos: dict[str, Monitor] = {}
    with ruta.open(newline="", encoding="utf-8") as f:
        for fila in csv.DictReader(f):
            monitor = equipos.setdefault(fila["equipo"], Monitor())
            monitor.nombre = fila["nombre"]
            monitor.vueltas.append(_vuelta(fila, ahora, desfase))
    return equipos


def _vuelta(fila: dict, ahora: float, desfase: float) -> Vuelta:
    inicio = datetime.fromisoformat(fila["hora"]).timestamp() + desfase if fila["hora"] else ahora
    v = Vuelta(int(fila["vuelta"]), inicio, fila["etiqueta"], fila["hora"],
               fila["estado"], fila["motivo"])
    v.tiempo_ms = int(fila["tiempo_ms"]) if fila["tiempo_ms"] else None
    v.distancia = float(fila["distancia_cm"]) if fila["distancia_cm"] else None
    v.linea_visible = float(fila["linea_visible"]) if fila["linea_visible"] else None
    v.pings = int(fila["pings"])
    v.parcial = fila["parcial"] == "1"
    # De cada pérdida solo se guardan cuántas, el total y la peor (no en los CSV antiguos).
    cuantas, total = int(fila["perdidas"]), float(fila["segundos_sin_linea"])
    if cuantas:
        peor = float(fila.get("peor_perdida_s") or total / cuantas)
        resto = (total - peor) / (cuantas - 1) if cuantas > 1 else 0.0
        v.perdidas = [Perdida(0.0, peor)] + [Perdida(0.0, resto) for _ in range(cuantas - 1)]
    # En una parcial, `hora` es la del primer mensaje visto y no la de salida.
    duracion = 0.0 if v.parcial else max((v.tiempo_ms or 0) / 1000, total)
    v.fin = min(ahora, inicio + duracion)
    return v


def listar_sesiones(carpeta: Path = CARPETA) -> list[str]:
    """Nombres de las sesiones con vueltas, de la menos a la más reciente."""
    rutas = sorted(carpeta.glob("*.csv"), key=lambda r: (r.stat().st_mtime, r.name))
    return [r.stem for r in rutas]


def leer_historial(carpeta: Path = CARPETA) -> dict[str, Monitor]:
    """Junta las vueltas de todas las sesiones."""
    equipos: dict[str, Monitor] = {}
    for ruta in sorted(carpeta.glob("*.csv")):
        for equipo, leido in leer_sesion(ruta).items():
            monitor = equipos.setdefault(equipo, Monitor())
            monitor.nombre = leido.nombre
            monitor.vueltas += leido.vueltas
    return equipos
