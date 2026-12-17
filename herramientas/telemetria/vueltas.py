"""Reconstruye las vueltas a partir de los mensajes. Sin red ni pantalla.

Todos los instantes `t` son segundos de un reloj monótono que aporta quien llama.
"""

import math
import statistics
from dataclasses import dataclass, field

from protocolo import Mensaje

LIMITE_VUELTA_MS = 20_000
LIMITE_BUSQUEDA_S = 5.0
PERIODO_PING_MS = 4_000
MARGEN_PING_MS = 200
DISTANCIA_CM = (5, 8)
SILENCIO_S = 15.0  # Casi cuatro PING seguidos sin llegar
DUPLICADO_S = 1.0

EN_CURSO = "en curso"
COMPLETADA = "completada"
NULA = "nula"
INTERRUMPIDA = "interrumpida"


@dataclass
class Perdida:
    inicio: float
    fin: float | None = None

    def duracion(self, t: float) -> float:
        return (t if self.fin is None else self.fin) - self.inicio


@dataclass
class Vuelta:
    numero: int
    inicio: float
    etiqueta: str = ""
    hora: str = ""
    estado: str = EN_CURSO
    motivo: str = ""
    fin: float | None = None
    tiempo_ms: int | None = None  # El oficial: END_LAP.time
    distancia: float | None = None
    linea_visible: float | None = None
    pings: int = 0
    ultimo_ping_ms: int | None = None
    perdidas: list[Perdida] = field(default_factory=list)
    parcial: bool = False  # No hemos visto todos sus mensajes

    @property
    def perdida_abierta(self) -> Perdida | None:
        if self.perdidas and self.perdidas[-1].fin is None:
            return self.perdidas[-1]
        return None

    def segundos_sin_linea(self, t: float) -> float:
        return sum(p.duracion(t) for p in self.perdidas)

    def pings_esperados(self) -> int | None:
        if self.tiempo_ms is None:
            return None
        return max(0, self.tiempo_ms - MARGEN_PING_MS) // PERIODO_PING_MS + 1


class Monitor:
    def __init__(self, etiqueta: str = ""):
        self.vueltas: list[Vuelta] = []
        self.etiqueta = etiqueta
        self.nombre = ""
        self.conectado = False
        self.ultimo_mensaje: float | None = None
        self.total_mensajes = 0
        self.mensajes_invalidos = 0

    @property
    def actual(self) -> Vuelta | None:
        if self.vueltas and self.vueltas[-1].estado == EN_CURSO:
            return self.vueltas[-1]
        return None

    @property
    def ultima(self) -> Vuelta | None:
        """Última vuelta terminada."""
        return next((v for v in reversed(self.vueltas) if v.estado != EN_CURSO), None)

    @property
    def mejor(self) -> Vuelta | None:
        """Vuelta completada más rápida."""
        return min((v for v in self.vueltas if v.estado == COMPLETADA),
                   key=lambda v: v.tiempo_ms, default=None)

    @property
    def ultima_completada(self) -> Vuelta | None:
        return next((v for v in reversed(self.vueltas) if v.estado == COMPLETADA), None)

    def conexion(self, conectado: bool, t: float) -> None:
        """Avisa de que la herramienta (no el coche) se conecta o se desconecta."""
        if not conectado and self.actual:
            self.actual.parcial = True
        if conectado and not self.conectado:
            self.ultimo_mensaje = t
            # LINE_FOUND pudo llegar durante el corte: no se puede juzgar la pérdida.
            if self.actual and self.actual.perdida_abierta:
                self.actual.perdida_abierta.fin = t
        self.conectado = conectado

    def tick(self, t: float) -> None:
        """Cierra vueltas que el coche ha abandonado sin enviar END_LAP."""
        vuelta = self.actual
        if vuelta is None or not self.conectado:
            return
        perdida = vuelta.perdida_abierta
        if perdida and perdida.duracion(t) > LIMITE_BUSQUEDA_S:
            self._cerrar(vuelta, NULA, t, f"más de {LIMITE_BUSQUEDA_S:g} s sin línea")
        elif self.ultimo_mensaje is not None and t - self.ultimo_mensaje > SILENCIO_S:
            self._cerrar(vuelta, INTERRUMPIDA, t, "el coche dejó de enviar mensajes")

    def procesar(self, mensaje: Mensaje, t: float, hora: str = "") -> None:
        self.tick(t)
        self.total_mensajes += 1
        if not mensaje.valido:
            self.mensajes_invalidos += 1
            return
        self.ultimo_mensaje = t
        self.nombre = mensaje.nombre

        accion, valor = mensaje.accion, mensaje.valor
        if accion == "START_LAP":
            self._empezar(t, hora)
            return
        if accion in ("PING", "END_LAP"):
            vuelta = self._vuelta_de(valor, t, hora)
            if accion == "PING":
                vuelta.pings += 1
                vuelta.ultimo_ping_ms = valor
            elif vuelta.tiempo_ms is None:
                self._terminar(vuelta, valor, t)
            return

        if accion in ("VISIBLE_LINE", "OBSTACLE_DETECTED"):
            # Pueden llegar justo después de END_LAP.
            if self.vueltas:
                vuelta = self.vueltas[-1]
                if accion == "VISIBLE_LINE":
                    vuelta.linea_visible = valor
                else:
                    vuelta.distancia = valor
            return

        vuelta = self.actual
        if vuelta is None:
            return
        if accion == "LINE_LOST":
            if vuelta.perdida_abierta is None:
                vuelta.perdidas.append(Perdida(t))
        elif accion in ("LINE_FOUND", "STOP_LINE_SEARCH") and vuelta.perdida_abierta:
            vuelta.perdida_abierta.fin = t

    def alternar_nula(self, numero: int | None = None) -> Vuelta | None:
        """Anula o vuelve a validar a mano una vuelta terminada; sin número, la última.

        None si no existe o sigue en curso.
        """
        vuelta = self.ultima if numero is None else next(
            (v for v in self.vueltas if v.numero == numero and v.estado != EN_CURSO), None)
        if vuelta is None:
            return None
        if vuelta.estado == NULA:
            vuelta.estado = COMPLETADA if vuelta.tiempo_ms is not None else INTERRUMPIDA
            vuelta.motivo = "corregida a mano"
        else:
            vuelta.estado, vuelta.motivo = NULA, "anulada a mano"
        return vuelta

    def _empezar(self, t: float, hora: str) -> None:
        vuelta = self.actual
        if vuelta:
            if t - vuelta.inicio < DUPLICADO_S and not vuelta.parcial:
                return  # QoS 1 permite duplicados
            self._cerrar(vuelta, INTERRUMPIDA, t, "empezó otra vuelta sin END_LAP")
        self._nueva(t, hora)

    def _nueva(self, inicio: float, hora: str, parcial: bool = False) -> Vuelta:
        vuelta = Vuelta(len(self.vueltas) + 1, inicio, self.etiqueta, hora, parcial=parcial)
        self.vueltas.append(vuelta)
        return vuelta

    def _vuelta_de(self, tiempo_ms: int, t: float, hora: str) -> Vuelta:
        """Vuelta a la que pertenece un mensaje con `time`.

        Tras anular una vuelta, la ESP sigue enviando sus PING: se reconocen porque
        su inicio es anterior al cierre, y no deben abrir una vuelta nueva.
        """
        if self.actual:
            return self.actual
        inicio = t - tiempo_ms / 1000
        if self.vueltas and inicio < self.vueltas[-1].fin:
            return self.vueltas[-1]
        return self._nueva(inicio, hora, parcial=True)

    def _terminar(self, vuelta: Vuelta, tiempo_ms: int, t: float) -> None:
        vuelta.tiempo_ms = tiempo_ms
        if vuelta.estado != NULA:
            vuelta.motivo = ""
            self._cerrar(vuelta, COMPLETADA, t)

    @staticmethod
    def _cerrar(vuelta: Vuelta, estado: str, t: float, motivo: str = "") -> None:
        vuelta.estado, vuelta.fin, vuelta.motivo = estado, t, motivo
        if vuelta.perdida_abierta:
            vuelta.perdida_abierta.fin = t


ORDEN_AJUSTE = ("KP", "KI", "KD", "V")
ALIAS_AJUSTE = {"VEL": "V", "VELOCIDAD": "V"}
# Significado de los números sueltos según cuántos haya.
SIN_NOMBRE = {2: ("KP", "KD"), 3: ("KP", "KD", "V"), 4: ORDEN_AJUSTE}


def normalizar_ajuste(texto: str) -> str:
    """Unifica "0.240 0,45 185" y "V=185 KP=0.24 KD=0.45" para que sean el mismo ajuste.

    Cualquier otro texto se respeta.
    """
    partes = texto.split()
    tal_cual = " ".join(partes)
    if all("=" in parte for parte in partes):
        pares = [tuple(parte.split("=", 1)) for parte in partes]
    else:
        pares = list(zip(SIN_NOMBRE.get(len(partes), ()), partes))
    valores = {}
    for clave, valor in pares:
        clave = ALIAS_AJUSTE.get(clave.upper(), clave.upper())
        try:
            numero = float(valor.replace(",", "."))
        except ValueError:
            return tal_cual
        if clave not in ORDEN_AJUSTE or clave in valores or not math.isfinite(numero):
            return tal_cual
        valores[clave] = f"{clave}={numero:g}"
    return " ".join(valores[c] for c in ORDEN_AJUSTE if c in valores) or tal_cual


@dataclass
class Resumen:
    terminadas: int
    completadas: int
    mejor: float | None = None
    media: float | None = None
    desviacion: float | None = None
    perdidas: int = 0
    distancia_media: float | None = None

    @property
    def porcentaje(self) -> float | None:
        return 100 * self.completadas / self.terminadas if self.terminadas else None


def resumir(vueltas: list[Vuelta]) -> Resumen:
    """Los tiempos (ms) solo cuentan vueltas completadas."""
    terminadas = [v for v in vueltas if v.estado != EN_CURSO]
    buenas = [v for v in terminadas if v.estado == COMPLETADA]
    tiempos = [v.tiempo_ms for v in buenas]
    distancias = [v.distancia for v in buenas if v.distancia is not None]
    return Resumen(
        len(terminadas), len(buenas),
        min(tiempos, default=None),
        statistics.mean(tiempos) if tiempos else None,
        statistics.stdev(tiempos) if len(tiempos) > 1 else None,
        sum(len(v.perdidas) for v in terminadas),
        statistics.mean(distancias) if distancias else None,
    )


def por_etiqueta(vueltas: list[Vuelta]) -> dict[str, Resumen]:
    grupos: dict[str, list[Vuelta]] = {}
    for vuelta in vueltas:
        if vuelta.estado != EN_CURSO:
            grupos.setdefault(vuelta.etiqueta, []).append(vuelta)
    return {etiqueta: resumir(grupo) for etiqueta, grupo in grupos.items()}


def clasificar(equipos: dict[str, Monitor]) -> list[tuple[str, Resumen]]:
    """Equipos por mejor vuelta. Los que aún no tienen tiempo van al final."""
    resumenes = [(equipo, resumir(m.vueltas)) for equipo, m in equipos.items()]
    return sorted(resumenes, key=lambda r: (r[1].mejor is None, r[1].mejor or 0, r[0]))


def clasificar_ultima(equipos: dict[str, Monitor],
                      propio: str) -> list[tuple[str, Vuelta | None]]:
    """Equipos por su última vuelta completada, salvo el nuestro, que cuenta con la mejor."""
    vueltas = [(equipo, m.mejor if equipo == propio else m.ultima_completada)
               for equipo, m in equipos.items()]
    return sorted(vueltas, key=lambda e: (e[1] is None, e[1].tiempo_ms if e[1] else 0, e[0]))


def requisitos(v: Vuelta) -> list[tuple[bool | None, str]]:
    """Comprueba una vuelta terminada contra la wiki. None = no aplica o no se sabe."""
    lista: list[tuple[bool | None, str]] = []
    if v.estado == COMPLETADA:
        lista.append((v.tiempo_ms <= LIMITE_VUELTA_MS,
                      f"Tiempo {v.tiempo_ms / 1000:.2f} s (máx. 20)"))
    else:
        lista.append((False, f"Vuelta {v.estado}: {v.motivo}"))

    if v.distancia is None:
        lista.append((None if v.parcial or v.estado != COMPLETADA else False,
                      "Sin OBSTACLE_DETECTED"))
    else:
        minimo, maximo = DISTANCIA_CM
        lista.append((minimo <= v.distancia <= maximo,
                      f"Obstáculo a {v.distancia:g} cm (5-8)"))

    esperados = v.pings_esperados()
    if esperados is None:
        lista.append((None, f"PING recibidos: {v.pings}"))
    else:
        lista.append((None if v.parcial else v.pings >= esperados,
                      f"PING {v.pings} de {esperados} (cada 4 s)"))

    if not v.perdidas:
        lista.append((None, "Sin pérdidas de línea"))
    else:
        peor = max(p.duracion(v.fin) for p in v.perdidas)
        lista.append((peor <= LIMITE_BUSQUEDA_S, f"Peor recuperación ≈{peor:.1f} s (máx. 5)"))

    if v.linea_visible is None:
        lista.append((None, "VISIBLE_LINE no enviado (opcional)"))
    else:
        lista.append((True, f"Línea visible {v.linea_visible:g} %"))
    return lista
