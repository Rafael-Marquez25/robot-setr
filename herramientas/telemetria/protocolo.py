"""Validación de los mensajes JSON definidos en la wiki de la práctica."""

import json
import math
from dataclasses import dataclass, field

# Acción -> campo numérico obligatorio (None si no lleva).
ACCIONES = {
    "START_LAP": None,
    "END_LAP": "time",
    "OBSTACLE_DETECTED": "distance",
    "LINE_LOST": None,
    "PING": "time",
    "INIT_LINE_SEARCH": None,
    "STOP_LINE_SEARCH": None,
    "LINE_FOUND": None,
    "VISIBLE_LINE": "value",
}

MAX_NOMBRE = 30


@dataclass
class Mensaje:
    texto: str  # Limpio, para la pantalla
    original: str = ""  # Tal como llegó, para el registro
    accion: str = ""
    nombre: str = ""  # team_name
    valor: float | None = None
    errores: list[str] = field(default_factory=list)

    @property
    def valido(self) -> bool:
        return not self.errores


def limpiar(texto: str) -> str:
    """Quita caracteres de control: el broker es público y esto va a la terminal."""
    return "".join(c if c.isprintable() else "·" for c in texto)


def _es_numero(valor) -> bool:
    return (isinstance(valor, (int, float)) and not isinstance(valor, bool)
            and math.isfinite(valor))


# Listas del ajuste: inicial en la etiqueta y cuántos números lleva. En los modos son KP, KD y
# velocidad. En "cambio", lo que define el cambio de modo en line_control.h: SOFT_ENTER_ERROR,
# TIGHT_ENTER_ERROR, TIGHT_EXIT_ERROR, TIGHT_EXIT_MS, STRAIGHT_ENTER_ERROR y STRAIGHT_CONFIRM_MS.
LISTAS_AJUSTE = {"recta": ("R", 3), "suave": ("S", 3), "cerrada": ("C", 3), "cambio": ("M", 6)}


def leer_controladores(etiqueta: str) -> dict[str, list[str]] | None:
    """Valores de cada lista de LISTAS_AJUSTE. None si la etiqueta no es de tres controladores."""
    partes = etiqueta.split(" ")
    if len(partes) != len(LISTAS_AJUSTE):
        return None
    listas = {}
    for parte, (nombre, (inicial, cuantos)) in zip(partes, LISTAS_AJUSTE.items()):
        clave, _, valores = parte.partition("=")
        listas[nombre] = valores.split("/")
        if clave != inicial or len(listas[nombre]) != cuantos or not all(listas[nombre]):
            return None
    return listas


def interpretar_ajuste(payload: bytes) -> str | None:
    """Ajuste que envía nuestro coche. None si no es válido.

    Con tres controladores, "R=0.133/0.1/170 S=0.115/0.12/160 C=0.14/0.1/150
    M=300/600/400/50/150/100". Con el firmware antiguo, "KP=0.24 KD=0.45 V=185".
    """
    try:
        datos = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    if not isinstance(datos, dict):
        return None
    if any(nombre in datos for nombre in LISTAS_AJUSTE):
        partes = []
        for nombre, (inicial, cuantos) in LISTAS_AJUSTE.items():
            lista = datos.get(nombre)
            if (not isinstance(lista, list) or len(lista) != cuantos
                    or not all(_es_numero(v) for v in lista)):
                return None
            partes.append(f"{inicial}=" + "/".join(f"{v:g}" for v in lista))
        return " ".join(partes)
    valores = [datos.get(campo) for campo in ("kp", "kd", "speed")]
    if not all(_es_numero(v) for v in valores):
        return None
    return "KP={:g} KD={:g} V={:g}".format(*valores)


def interpretar(payload: bytes, equipo: str) -> Mensaje:
    texto = payload.decode("utf-8", errors="replace")
    mensaje = Mensaje(limpiar(texto), texto)
    try:
        datos = json.loads(texto)
    except (ValueError, RecursionError):
        mensaje.errores.append("no es JSON válido")
        return mensaje
    if not isinstance(datos, dict):
        mensaje.errores.append("no es un objeto JSON")
        return mensaje

    nombre = datos.get("team_name")
    if not isinstance(nombre, str) or not nombre.strip():
        mensaje.errores.append("falta team_name")
    else:
        mensaje.nombre = limpiar(nombre.strip())[:MAX_NOMBRE]
    if datos.get("id") != equipo:
        mensaje.errores.append(f'id debe ser "{equipo}"')

    accion = datos.get("action")
    if not isinstance(accion, str) or accion not in ACCIONES:
        mensaje.errores.append("action desconocida")
        return mensaje
    mensaje.accion = accion

    campo = ACCIONES[accion]
    if campo is None:
        return mensaje
    valor = datos.get(campo)
    if not _es_numero(valor) or valor < 0:
        mensaje.errores.append(f"{campo} debe ser un número >= 0")
    elif campo == "time" and not isinstance(valor, int):
        mensaje.errores.append("time debe ser un entero (ms)")
    elif campo == "value" and valor > 100:
        mensaje.errores.append("value debe estar entre 0 y 100")
    else:
        mensaje.valor = valor
    return mensaje
