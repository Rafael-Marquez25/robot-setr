#!/usr/bin/env python3
"""Telemetría en la terminal del coche sigue líneas de SETR. Solo escucha, nunca publica."""

import argparse
import codecs
import os
import queue
import select
import sys
import termios
import time
import tty
from contextlib import contextmanager
from datetime import datetime

import paho.mqtt.client as mqtt
from rich.console import Console
from rich.live import Live

from interfaz import Vista, dibujar, tabla_equipos, tabla_resumen
from protocolo import ACCIONES, interpretar, interpretar_ajuste, limpiar
from sesion import Sesion, leer_historial
from vueltas import Monitor, Vuelta, normalizar_ajuste, por_etiqueta

REFRESCO_S = 0.1
GUARDADO_S = 1.0
RAIZ = "/SETR/2026/"
MAX_EQUIPOS = 200  # El broker es público: cota para topics inventados
MAX_ETIQUETA = 40
ESTILOS = {"START_LAP": "cyan", "END_LAP": "bold green", "LINE_LOST": "red",
           "LINE_FOUND": "green", "OBSTACLE_DETECTED": "yellow", "PING": "dim"}
UNIDADES = {"time": "ms", "distance": "cm", "value": "%"}


def argumentos() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--equipo", default=os.environ.get("SETR_EQUIPO", "01"),
                   help="ID de vuestro equipo (por defecto: SETR_EQUIPO o 01)")
    p.add_argument("--host", default="193.147.79.117", help="servidor MQTT")
    p.add_argument("--puerto", type=int, default=21883)
    p.add_argument("--etiqueta", default="", help='PID y velocidad de las próximas vueltas, p. ej. "0.24 0.45 185"')
    p.add_argument("--historial", action="store_true",
                   help="compara ajustes y equipos con todas las sesiones guardadas y sale")
    args = p.parse_args()
    if not args.equipo or any(c in args.equipo for c in "/+#"):
        p.error("el ID de equipo no puede estar vacío ni contener / + #")
    return args


def topic_ajuste(equipo: str) -> str:
    return f"{RAIZ}{equipo}/ajuste"


def crear_cliente(topics: list[str], cola: queue.Queue) -> mqtt.Client:
    """paho trabaja en su hilo y solo deja avisos en la cola, con su instante de llegada."""
    cliente = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

    def al_conectar(cliente, _datos, _flags, codigo, _props):
        if codigo.is_failure:
            cola.put(("corte", time.monotonic(), f"rechazado: {codigo}"))
        else:
            cliente.subscribe([(topic, 1) for topic in topics])

    def al_suscribir(_cliente, _datos, _mid, codigos, _props):
        if codigos[0].is_failure:
            cola.put(("corte", time.monotonic(), f"suscripción rechazada: {codigos[0]}"))
        else:
            cola.put(("conectado", time.monotonic(), None))

    cliente.on_connect = al_conectar
    cliente.on_subscribe = al_suscribir
    cliente.on_connect_fail = lambda *_: cola.put(
        ("corte", time.monotonic(), "sin conexión con el servidor, reintentando"))
    cliente.on_disconnect = lambda _c, _d, _f, codigo, _p: cola.put(
        ("corte", time.monotonic(), f"desconectado ({codigo}), reintentando"))
    cliente.on_message = lambda _c, _d, m: cola.put(
        ("mensaje", time.monotonic(), (m.topic, m.payload, m.retain)))
    cliente.reconnect_delay_set(min_delay=1, max_delay=5)
    return cliente


@contextmanager
def teclado():
    """Lee teclas sueltas sin eco y deja la terminal como estaba al salir."""
    fd = sys.stdin.fileno()
    previo = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        yield fd
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, previo)


class Aplicacion:
    def __init__(self, args: argparse.Namespace):
        self.equipo = args.equipo
        self.monitor = Monitor(normalizar_ajuste(args.etiqueta[:MAX_ETIQUETA]))
        self.equipos = {args.equipo: self.monitor}
        self.vista = Vista(f"{RAIZ}{args.equipo}/", equipo=args.equipo)
        self.anotando: Vuelta | None = None  # Vuelta que recibirá el ajuste escrito
        self.ultimo_ajuste = self.monitor.etiqueta
        self.sesion = Sesion(datetime.now().strftime("%Y%m%d-%H%M%S"))
        self.salir = False

    def atender(self, tipo: str, t: float, dato) -> None:
        hora = datetime.now()
        reloj = hora.strftime("%H:%M:%S")
        if tipo != "mensaje":
            conectado = tipo == "conectado"
            texto = "conectado" if conectado else dato
            for monitor in self.equipos.values():
                monitor.conexion(conectado, t)
            if texto != self.vista.conexion:
                evento = (reloj, "green" if conectado else "red", texto)
                self.vista.eventos.append(evento)
                self.vista.eventos_equipos.append(evento)
            self.vista.conexion = texto
            return

        topic, payload, retenido = dato
        if topic == topic_ajuste(self.equipo):
            if not retenido:
                self._ajuste_del_coche(payload, hora)
            return
        equipo = topic.removeprefix(RAIZ).removesuffix("/")
        monitor = self.equipos.get(equipo)
        if monitor is None:
            if retenido or len(self.equipos) >= MAX_EQUIPOS:
                return
            monitor = self.equipos[equipo] = Monitor()
            monitor.conexion(True, t)
        mensaje = interpretar(payload, equipo)
        if retenido:  # Es antiguo: no corresponde a lo que hace ahora el coche.
            self._evento(equipo, reloj, "dim", f"retenido, ignorado: {mensaje.texto}")
            return
        self.sesion.guardar_mensaje(hora.isoformat(timespec="milliseconds"), limpiar(equipo),
                                    mensaje.original, mensaje.errores)
        monitor.procesar(mensaje, t, hora.isoformat(timespec="seconds"))
        if mensaje.valido:
            campo = ACCIONES[mensaje.accion]
            valor = f" {mensaje.valor:g} {UNIDADES[campo]}" if campo == "value" else (
                f" {mensaje.valor} {UNIDADES[campo]}" if campo else "")
            self._evento(equipo, reloj, ESTILOS.get(mensaje.accion, ""), mensaje.accion + valor,
                         rutina=mensaje.accion == "PING")
        else:
            self._evento(equipo, reloj, "bold red",
                         f"{'; '.join(mensaje.errores)}: {mensaje.texto}")

    def _ajuste_del_coche(self, payload: bytes, hora: datetime) -> None:
        """El coche lo envía justo después de START_LAP: es el de la vuelta en curso."""
        ajuste = interpretar_ajuste(payload)
        texto = payload.decode("utf-8", errors="replace")
        self.sesion.guardar_mensaje(hora.isoformat(timespec="milliseconds"), limpiar(self.equipo),
                                    texto, [] if ajuste else ["ajuste incorrecto"])
        reloj = hora.strftime("%H:%M:%S")
        if ajuste is None:
            self._evento(self.equipo, reloj, "bold red", f"ajuste incorrecto: {limpiar(texto)}")
            return
        if self.monitor.actual:
            self.monitor.actual.etiqueta = ajuste
            self.ultimo_ajuste = ajuste
        self._evento(self.equipo, reloj, "cyan", f"ajuste {ajuste}")

    def _evento(self, equipo: str, reloj: str, estilo: str, texto: str,
                rutina: bool = False) -> None:
        if equipo == self.equipo:
            self.vista.eventos.append((reloj, estilo, texto))
        if not rutina:  # Los PING de todos taparían lo demás
            self.vista.eventos_equipos.append(
                (reloj, estilo, f"[{limpiar(equipo)[:12]}] {texto}"))

    def _preguntar(self, vuelta: Vuelta | None) -> None:
        """Pide PID y velocidad para `vuelta`, o para las próximas si es None."""
        self.anotando = vuelta
        destino = f"la vuelta {vuelta.numero}" if vuelta else "las próximas vueltas"
        repetir = f", vacío = {self.ultimo_ajuste}" if vuelta and self.ultimo_ajuste else ""
        self.vista.pregunta = f"Ajuste de {destino} (KP KD VEL{repetir})"
        self.vista.entrada = ""

    def _aceptar(self) -> None:
        ajuste = normalizar_ajuste(self.vista.entrada)
        self.vista.entrada = None
        if self.anotando is None:
            self.monitor.etiqueta = ajuste
        else:
            ajuste = ajuste or self.ultimo_ajuste
            if ajuste:
                self.anotando.etiqueta = ajuste
        self.ultimo_ajuste = ajuste or self.ultimo_ajuste

    def pulsar(self, texto: str) -> None:
        if self.vista.entrada is not None and texto.startswith("\x1b"):
            self.vista.entrada = None
            return
        if texto.startswith("\x1b"):
            return  # Flechas y teclas de función
        for tecla in texto:
            if self.vista.entrada is not None:
                self._escribir(tecla)
            elif tecla == "q":
                self.salir = True
            elif tecla == "c":
                self.vista.comparar = not self.vista.comparar
            elif tecla == "e":
                self._preguntar(None)
            elif tecla == "p":
                # Se fija ahora: si acaba otra vuelta mientras se escribe, no cambia.
                if self.monitor.ultima:
                    self._preguntar(self.monitor.ultima)
                else:
                    self._evento(self.equipo, datetime.now().strftime("%H:%M:%S"), "yellow",
                                 "todavía no hay vueltas que anotar")
            elif tecla == "n":
                self.monitor.alternar_nula()

    def _escribir(self, tecla: str) -> None:
        if tecla in "\r\n":
            self._aceptar()
        elif tecla in "\x7f\b":
            self.vista.entrada = self.vista.entrada[:-1]
        elif tecla.isprintable() and len(self.vista.entrada) < MAX_ETIQUETA:
            self.vista.entrada += tecla

    def ejecutar(self, cliente: mqtt.Client, cola: queue.Queue, consola: Console) -> None:
        decodificador = codecs.getincrementaldecoder("utf-8")("ignore")

        def pantalla():
            return dibujar(self.equipos, self.vista, time.monotonic(),
                           consola.width, consola.height)

        with teclado() as fd, Live(pantalla(), console=consola, screen=True,
                                   auto_refresh=False) as live:
            cliente.loop_start()
            guardado = time.monotonic()
            while not self.salir:
                if select.select([fd], [], [], REFRESCO_S)[0]:
                    datos = os.read(fd, 1024)
                    if not datos:
                        break  # Se cerró la terminal
                    self.pulsar(decodificador.decode(datos))
                while True:
                    try:
                        aviso = cola.get_nowait()
                    except queue.Empty:
                        break
                    self.atender(*aviso)
                ahora = time.monotonic()
                for monitor in self.equipos.values():
                    monitor.tick(ahora)
                if ahora - guardado >= GUARDADO_S:
                    self.sesion.guardar_vueltas(self.equipos)
                    guardado = ahora
                live.update(pantalla(), refresh=True)


def main() -> int:
    args = argumentos()
    consola = Console()
    if args.historial:
        equipos = leer_historial()
        if not equipos:
            consola.print("Todavía no hay sesiones guardadas.")
        else:
            if args.equipo in equipos:
                consola.print(f"Equipo {args.equipo}, por PID y velocidad", style="bold")
                consola.print(tabla_resumen(por_etiqueta(equipos[args.equipo].vueltas)))
                consola.print()
            consola.print("Equipos, por mejor vuelta", style="bold")
            consola.print(tabla_equipos(equipos, args.equipo, completa=False))
        return 0
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Esta herramienta necesita una terminal interactiva.", file=sys.stderr)
        return 1

    cola: queue.Queue = queue.Queue()
    app = Aplicacion(args)
    cliente = crear_cliente([f"{RAIZ}+/", topic_ajuste(args.equipo)], cola)
    cliente.connect_async(args.host, args.puerto, keepalive=15)
    try:
        app.ejecutar(cliente, cola, consola)
    except KeyboardInterrupt:
        pass
    finally:
        cliente.disconnect()
        cliente.loop_stop()
        app.sesion.guardar_vueltas(app.equipos)
    if app.sesion.csv.exists():
        consola.print(tabla_resumen(por_etiqueta(app.monitor.vueltas)))
        consola.print(f"Sesión guardada en {app.sesion.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
