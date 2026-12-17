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
from pathlib import Path

import paho.mqtt.client as mqtt
from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.text import Text

from interfaz import Vista, dibujar, segundos, tabla_equipos, tabla_resumen
from protocolo import ACCIONES, interpretar, interpretar_ajuste, leer_controladores, limpiar
from sesion import CARPETA, Sesion, leer_historial, leer_sesion, listar_sesiones
from vueltas import Monitor, Vuelta, clasificar, normalizar_ajuste, por_etiqueta, resumir

REFRESCO_S = 0.1
GUARDADO_S = 1.0
RAIZ = "/SETR/2026/"
SERVIDOR = "193.147.79.117"
MAX_EQUIPOS = 200  # El broker es público: cota para topics inventados
MAX_ETIQUETA = 40
ESTILOS = {"START_LAP": "cyan", "END_LAP": "bold green", "LINE_LOST": "red",
           "LINE_FOUND": "green", "OBSTACLE_DETECTED": "yellow", "PING": "dim"}
UNIDADES = {"time": "ms", "distance": "cm", "value": "%"}


def argumentos() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--equipo", default=os.environ.get("SETR_EQUIPO", "01"),
                   help="ID de vuestro equipo (por defecto: SETR_EQUIPO o 01)")
    p.add_argument("--host", default=SERVIDOR, help="servidor MQTT")
    p.add_argument("--puerto", type=int, default=21883)
    p.add_argument("--etiqueta", default="", help='PID y velocidad de las próximas vueltas, p. ej. "0.24 0.45 185"')
    p.add_argument("--historial", action="store_true",
                   help="compara ajustes y equipos con todas las sesiones guardadas y sale")
    cual = p.add_mutually_exclusive_group()
    cual.add_argument("--sesion", nargs="?", const="", metavar="NOMBRE",
                      help="sigue con esa sesión en lugar de la última; sin nombre, las lista")
    cual.add_argument("--nueva", nargs="?", const="", metavar="NOMBRE",
                      help="empieza una sesión nueva (por defecto, con la fecha y hora)")
    args = p.parse_args()
    for nombre in (args.sesion, args.nueva):
        if nombre and (nombre.startswith(".") or "/" in nombre or not nombre.isprintable()):
            p.error("el nombre de la sesión no puede contener / ni empezar por punto")
    if not args.equipo or any(c in args.equipo for c in "/+#"):
        p.error("el ID de equipo no puede estar vacío ni contener / + #")
    return args


def elegir_sesion(args: argparse.Namespace, carpeta: Path = CARPETA) -> tuple[str, bool]:
    """Nombre de la sesión y si ya existe. ValueError si no se puede usar la pedida."""
    nombres = listar_sesiones(carpeta)
    if args.sesion:
        if args.sesion not in nombres:
            raise ValueError(f"No existe la sesión {args.sesion}. Con --sesion las ves todas.")
        return args.sesion, True
    if args.nueva:
        if args.nueva in nombres or (carpeta / f"{args.nueva}.jsonl").exists():
            raise ValueError(f"La sesión {args.nueva} ya existe. Ábrela con --sesion.")
        return args.nueva, False
    # Con otro servidor son pruebas: no deben mezclarse con las vueltas reales.
    if args.nueva is None and nombres and args.host == SERVIDOR:
        return nombres[-1], True
    return datetime.now().strftime("%Y%m%d-%H%M%S"), False


def tabla_sesiones(equipo: str, carpeta: Path = CARPETA) -> Table:
    tabla = Table(box=None, pad_edge=False)
    for nombre in ("Sesión", "Nuestras vueltas", "Mejor", "Equipos"):
        tabla.add_column(nombre, justify="left" if nombre == "Sesión" else "right")
    for nombre in listar_sesiones(carpeta):
        equipos = leer_sesion(carpeta / f"{nombre}.csv")
        r = resumir(equipos[equipo].vueltas if equipo in equipos else [])
        tabla.add_row(Text(nombre), str(r.terminadas), segundos(r.mejor), str(len(equipos)))
    return tabla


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
    def __init__(self, args: argparse.Namespace, sesion: Sesion,
                 equipos: dict[str, Monitor] | None = None):
        self.equipo = args.equipo
        self.equipos = equipos or {}  # Los de la sesión que se retoma
        self.monitor = self.equipos.setdefault(args.equipo, Monitor())
        self.monitor.etiqueta = normalizar_ajuste(args.etiqueta[:MAX_ETIQUETA])
        self.vista = Vista(f"{RAIZ}{args.equipo}/", equipo=args.equipo, sesion=sesion.nombre)
        self.anotando: Vuelta | None = None  # Vuelta que recibirá el ajuste escrito
        self.anulando: int | None = None  # Vuelta propuesta mientras se pregunta cuál anular
        # Igual en la comparativa: la mejor de cada equipo, por orden. None si no se pregunta.
        self.mejores: dict[str, Vuelta] | None = None
        self.ultimo_ajuste = self.monitor.etiqueta
        self.sesion = sesion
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
        self.anotando, self.anulando, self.mejores = vuelta, None, None
        destino = f"la vuelta {vuelta.numero}" if vuelta else "las próximas vueltas"
        # El de tres controladores no cabe en el pie: taparía lo que se escribe.
        ultimo = "el último" if leer_controladores(self.ultimo_ajuste) else self.ultimo_ajuste
        repetir = f", vacío = {ultimo}" if vuelta and ultimo else ""
        self.vista.pregunta = f"Ajuste de {destino} (KP KD VEL{repetir})"
        self.vista.entrada = ""

    def _preguntar_nula(self, aviso: str = "") -> None:
        self.vista.pregunta = f"{aviso}Vuelta a anular o validar (vacío = {self.anulando})"
        self.vista.entrada = ""

    def _aceptar_nula(self) -> None:
        texto = self.vista.entrada.strip()
        numero = int(texto) if texto.isdecimal() else None if texto else self.anulando
        vuelta = self.monitor.alternar_nula(numero) if numero is not None else None
        if vuelta is None:
            self._preguntar_nula(f"No hay vuelta terminada {texto}. ")
            return
        self.vista.entrada = None
        self._evento(self.equipo, datetime.now().strftime("%H:%M:%S"), "yellow",
                     f"vuelta {vuelta.numero}: {vuelta.estado}")

    def _preguntar_mejor(self, aviso: str = "Anular la mejor vuelta del") -> None:
        lider = next(iter(self.mejores), None)
        vacio = "" if lider is None else (
            f" (vacío = {limpiar(lider)[:12]}, {segundos(self.mejores[lider].tiempo_ms)} s)")
        self.vista.pregunta = f"{aviso} equipo{vacio}"
        self.vista.entrada = ""

    def _buscar_equipo(self, texto: str) -> str | None:
        """Por su ID. Vale sin los ceros iniciales si no hay duda."""
        if texto in self.equipos:
            return texto
        parecidos = [e for e in self.equipos if texto and e.lstrip("0") == texto.lstrip("0")]
        return parecidos[0] if len(parecidos) == 1 else None

    def _aceptar_mejor(self) -> None:
        """Vacío, `equipo` (anula su mejor) o `equipo vuelta` (anula o recupera esa)."""
        texto = self.vista.entrada.strip()
        equipo = self._buscar_equipo(texto) if texto else next(iter(self.mejores), None)
        numero = self.mejores[equipo].numero if equipo in self.mejores else None
        if equipo is None:
            nombre, _, resto = texto.rpartition(" ")
            equipo = self._buscar_equipo(nombre.strip())
            numero = int(resto) if resto.isdecimal() else None
        vuelta = self.equipos[equipo].alternar_nula(numero) if (
            equipo is not None and numero is not None) else None
        if vuelta is None:
            self._preguntar_mejor(f"No hay vuelta para «{texto[:10]}»:")
            return
        self.vista.entrada = None
        mejor = self.equipos[equipo].mejor
        self._evento(equipo, datetime.now().strftime("%H:%M:%S"), "yellow",
                     f"vuelta {vuelta.numero} ({segundos(vuelta.tiempo_ms)} s): {vuelta.estado}, "
                     f"mejor {segundos(mejor.tiempo_ms if mejor else None)}. "
                     f"Deshacer: n, {limpiar(equipo)[:12]} {vuelta.numero}")

    def _aceptar(self) -> None:
        if self.mejores is not None:
            self._aceptar_mejor()
            return
        if self.anulando is not None:
            self._aceptar_nula()
            return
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
                self.vista.ranking = False
            elif tecla == "r":
                self.vista.ranking = not self.vista.ranking
                self.vista.comparar = True
            elif tecla == "e":
                self._preguntar(None)
            elif tecla == "p":
                # Se fija ahora: si acaba otra vuelta mientras se escribe, no cambia.
                if self.monitor.ultima:
                    self._preguntar(self.monitor.ultima)
                else:
                    self._evento(self.equipo, datetime.now().strftime("%H:%M:%S"), "yellow",
                                 "todavía no hay vueltas que anotar")
            elif tecla == "n" and self.vista.comparar:
                # Se fijan al preguntar: si alguien mejora mientras se escribe, no se anula esa.
                self.mejores = {e: self.equipos[e].mejor for e, r in clasificar(self.equipos)
                                if r.mejor is not None}
                if any(m.ultima for m in self.equipos.values()):
                    self._preguntar_mejor()
                else:
                    self._evento(self.equipo, datetime.now().strftime("%H:%M:%S"), "yellow",
                                 "todavía no hay vueltas que anular")
            elif tecla == "n":
                self.mejores = None
                # Como con `p`, la propuesta se fija al preguntar.
                if self.monitor.ultima:
                    self.anulando = self.monitor.ultima.numero
                    self._preguntar_nula()
                else:
                    self._evento(self.equipo, datetime.now().strftime("%H:%M:%S"), "yellow",
                                 "todavía no hay vueltas que anular")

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
    if args.sesion == "":
        consola.print(tabla_sesiones(args.equipo))
        return 0
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Esta herramienta necesita una terminal interactiva.", file=sys.stderr)
        return 1

    cola: queue.Queue = queue.Queue()
    try:
        nombre, existe = elegir_sesion(args)
        sesion = Sesion(nombre)
        if not sesion.bloquear():
            raise ValueError(f"La sesión {nombre} ya está abierta en otra ventana. "
                             "Ciérrala o usa --nueva.")
        # Se lee ya bloqueada, para no partir de datos a medio actualizar.
        equipos = leer_sesion(sesion.csv) if existe else None
    except (KeyError, ValueError) as error:
        print(f"No se puede abrir la sesión: {error}", file=sys.stderr)
        return 1
    app = Aplicacion(args, sesion, equipos)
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
