"""Guarda cada sesión en disco: mensajes en bruto (.jsonl) y vueltas (.csv)."""

import csv
import json
import os
from pathlib import Path

from vueltas import EN_CURSO, Monitor, Vuelta

CARPETA = Path(__file__).resolve().parent / "sesiones"
CAMPOS = ["equipo", "nombre", "vuelta", "hora", "etiqueta", "estado", "motivo", "tiempo_ms", "perdidas",
          "segundos_sin_linea", "distancia_cm", "linea_visible", "pings", "parcial"]


class Sesion:
    def __init__(self, nombre: str, carpeta: Path = CARPETA):
        self.mensajes = carpeta / f"{nombre}.jsonl"
        self.csv = carpeta / f"{nombre}.csv"
        self._ultimas_filas: list[dict] = []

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


def _fila(v: Vuelta) -> dict:
    return {
        "vuelta": v.numero, "hora": v.hora, "etiqueta": v.etiqueta, "estado": v.estado,
        "motivo": v.motivo, "tiempo_ms": v.tiempo_ms, "perdidas": len(v.perdidas),
        "segundos_sin_linea": round(v.segundos_sin_linea(v.fin), 2),
        "distancia_cm": v.distancia, "linea_visible": v.linea_visible,
        "pings": v.pings, "parcial": int(v.parcial),
    }


def leer_historial(carpeta: Path = CARPETA) -> dict[str, Monitor]:
    """Recupera lo necesario para resumir las vueltas de todas las sesiones."""
    equipos: dict[str, Monitor] = {}
    for ruta in sorted(carpeta.glob("*.csv")):
        with ruta.open(newline="", encoding="utf-8") as f:
            for fila in csv.DictReader(f):
                v = Vuelta(int(fila["vuelta"]), 0.0, fila["etiqueta"], fila["hora"],
                           fila["estado"], fila["motivo"], 0.0)
                v.tiempo_ms = int(fila["tiempo_ms"]) if fila["tiempo_ms"] else None
                v.distancia = float(fila["distancia_cm"]) if fila["distancia_cm"] else None
                v.perdidas = [None] * int(fila["perdidas"])  # Solo importa cuántas
                monitor = equipos.setdefault(fila["equipo"], Monitor())
                monitor.nombre = fila["nombre"]
                monitor.vueltas.append(v)
    return equipos
