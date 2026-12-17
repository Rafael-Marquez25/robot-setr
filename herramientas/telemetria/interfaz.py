"""Dibuja el estado del monitor con rich. No modifica nada."""

from collections import deque
from dataclasses import dataclass, field
from textwrap import wrap

from rich.layout import Layout
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from protocolo import leer_controladores, limpiar
from vueltas import (COMPLETADA, EN_CURSO, INTERRUMPIDA, LIMITE_VUELTA_MS, NULA, Monitor,
                     Resumen, Vuelta, clasificar, clasificar_ultima, por_etiqueta, requisitos, resumir)

ANCHO_DOS_COLUMNAS = 100
ANCHO_TABLA_COMPLETA = 120  # Con dos columnas y menos ancho se ocultan datos secundarios
ANCHO_COLUMNAS_AJUSTE = 23  # Lo que ocupan Mejor, Media y Compl. en "Por ajuste"
ALTO_CONTROLADORES = 6
COLOR_ESTADO = {COMPLETADA: "green", NULA: "red", INTERRUMPIDA: "yellow", EN_CURSO: "cyan"}


@dataclass
class Vista:
    topic: str
    conexion: str = "conectando..."
    eventos: deque = field(default_factory=lambda: deque(maxlen=100))  # (hora, estilo, texto)
    eventos_equipos: deque = field(default_factory=lambda: deque(maxlen=100))
    equipo: str = ""  # El nuestro
    entrada: str | None = None  # Texto que se está escribiendo
    pregunta: str = ""
    sesion: str = ""
    comparar: bool = False  # Pantalla de todos los equipos
    ranking: bool = False  # En esa pantalla, por última vuelta en lugar de por la mejor


def segundos(ms: float | None) -> str:
    return "—" if ms is None else f"{ms / 1000:.2f}"


def _cabecera(equipos: dict[str, Monitor], vista: Vista, t: float) -> Text:
    monitor = equipos[vista.equipo]
    color = "green" if monitor.conectado else "red"
    texto = Text.assemble((" ● ", color), (vista.conexion, color), "  ", (vista.topic, "bold"))
    if monitor.conectado and monitor.total_mensajes:
        texto.append(f"  último mensaje hace {t - monitor.ultimo_mensaje:.0f} s", "dim")
    if monitor.mensajes_invalidos:
        texto.append(f"  mensajes incorrectos: {monitor.mensajes_invalidos}", "bold red")
    if vista.comparar and vista.ranking:
        con_tiempo = [equipo for equipo, v in clasificar_ultima(equipos, vista.equipo) if v]
    else:
        con_tiempo = [equipo for equipo, r in clasificar(equipos) if r.mejor is not None]
    if vista.equipo in con_tiempo:
        texto.append(f"  puesto {con_tiempo.index(vista.equipo) + 1} de {len(con_tiempo)}", "bold")
    return texto


def _actual(monitor: Monitor, t: float) -> Panel:
    v = monitor.actual
    if v is None:
        return Panel(Text("Esperando START_LAP...\n", "dim"), title="Vuelta actual")
    ms = (t - v.inicio) * 1000
    limite = "bold red" if ms > LIMITE_VUELTA_MS else "bold cyan"
    texto = Text.assemble((f"{segundos(ms)} s", limite), f"   vuelta {v.numero}")
    mejor = resumir(monitor.vueltas).mejor
    if mejor is not None:
        texto.append(f"   mejor {segundos(mejor)} s", "dim")
    if ms > LIMITE_VUELTA_MS:
        texto.append("   supera los 20 s", "red")
    perdida = v.perdida_abierta
    if perdida:
        texto.append(f"\nLÍNEA PERDIDA hace {perdida.duracion(t):.1f} s (máx. 5)", "bold red")
    else:
        texto.append("\nEn línea", "green")
    texto.append(f"   pérdidas {len(v.perdidas)}   PING {segundos(v.ultimo_ping_ms)} s")
    if v.parcial:
        texto.append("   datos parciales", "yellow")
    return Panel(texto, title="Vuelta actual", border_style="cyan")


def _vuelta_con_controladores(monitor: Monitor) -> Vuelta | None:
    """La más reciente con el ajuste de los tres controladores."""
    return next((v for v in reversed(monitor.vueltas) if leer_controladores(v.etiqueta)), None)


def _controladores(v: Vuelta) -> Panel:
    listas = leer_controladores(v.etiqueta)
    suave, cerrada, salida, salida_ms, recta, recta_ms = listas["cambio"]
    entradas = {"recta": f"<{recta}/{recta_ms}ms", "suave": f">{suave} <{salida}/{salida_ms}ms",
                "cerrada": f">{cerrada}"}
    tabla = Table(expand=True, box=None, pad_edge=False, padding=(0, 1, 0, 0))
    tabla.add_column("Modo", no_wrap=True)
    for nombre in ("KP", "KD", "V"):
        tabla.add_column(nombre, justify="right", no_wrap=True)
    tabla.add_column("Entra", no_wrap=True)
    for modo, nombre in (("recta", "Recta"), ("suave", "Suave"), ("cerrada", "Cerr.")):
        tabla.add_row(nombre, *(Text(valor) for valor in listas[modo]), Text(entradas[modo]))
    return Panel(tabla, title=f"Controladores, vuelta {v.numero}")


def abreviar_ajuste(etiqueta: str, referencia: str) -> str:
    """Frente al ajuste del panel de controladores, deja solo lo que cambia."""
    if not (leer_controladores(etiqueta) and leer_controladores(referencia)):
        return etiqueta
    distintas = [a for a, b in zip(etiqueta.split(" "), referencia.split(" ")) if a != b]
    return " ".join(distintas) or "actual"


def _tabla_vueltas(monitor: Monitor, filas: int, completa: bool = True,
                   referencia: str = "") -> Panel:
    tabla = Table(expand=True, box=None, pad_edge=False)
    for nombre, opciones in (
        ("#", {"justify": "right"}), ("Tiempo", {"justify": "right"}),
        ("Dif.", {"justify": "right"}), ("Pérd.", {"justify": "right"}),
        ("Sin línea", {"justify": "right"}), ("Dist.", {"justify": "right"}),
        ("Estado", {}), ("Ajuste", {"ratio": 1, "no_wrap": False, "overflow": "fold"}),
    ):
        if completa or nombre not in ("Sin línea", "Dist."):
            tabla.add_column(nombre, **{"no_wrap": True, **opciones})
    terminadas = [v for v in monitor.vueltas if v.estado != EN_CURSO]
    mejor = resumir(terminadas).mejor
    for v in list(reversed(terminadas))[:max(1, filas)]:
        buena = v.estado == COMPLETADA
        es_mejor = buena and v.tiempo_ms == mejor
        diferencia = "mejor" if es_mejor else (
            f"+{segundos(v.tiempo_ms - mejor)}" if buena else "")
        color = COLOR_ESTADO[v.estado]
        secundarios = [
            f"{v.segundos_sin_linea(v.fin):.1f}" if v.perdidas else "—",
            "—" if v.distancia is None else f"{v.distancia:g}"] if completa else []
        tabla.add_row(
            str(v.numero), Text(segundos(v.tiempo_ms), "bold green" if es_mejor else ""),
            diferencia, str(len(v.perdidas)), *secundarios,
            Text(v.estado + ("*" if v.parcial else ""), color),
            Text(abreviar_ajuste(v.etiqueta, referencia)))
    return Panel(tabla, title="Vueltas (s, cm)")


def tabla_resumen(grupos: dict[str, Resumen], completa: bool = True) -> Table:
    tabla = Table(expand=True, box=None, pad_edge=False)
    tabla.add_column("Ajuste", ratio=1, overflow="fold")
    columnas = ("Mejor", "Media", "Compl.") + (("Desv.", "Pérd.") if completa else ())
    for nombre in columnas:
        tabla.add_column(nombre, justify="right", no_wrap=True)
    for nombre, r in grupos.items():
        fila = [segundos(r.mejor), segundos(r.media), f"{r.completadas}/{r.terminadas}"]
        fila += [segundos(r.desviacion), str(r.perdidas)] if completa else []
        tabla.add_row(Text(nombre or "sin anotar"), *fila)
    return tabla


def _resumen(monitor: Monitor, sesion: str) -> Panel:
    r = resumir(monitor.vueltas)
    ultima = next((v for v in reversed(monitor.vueltas) if v.estado == COMPLETADA), None)
    tabla = Table.grid(padding=(0, 2))
    porcentaje = "—" if r.porcentaje is None else f"{r.porcentaje:.0f} %"
    distancia = "—" if r.distancia_media is None else f"{r.distancia_media:.1f} cm"
    tabla.add_row("Mejor", Text(segundos(r.mejor), "bold green"),
                  "Última", segundos(ultima.tiempo_ms if ultima else None))
    tabla.add_row("Media", segundos(r.media), "Desviación", segundos(r.desviacion))
    tabla.add_row("Completadas", f"{r.completadas}/{r.terminadas} ({porcentaje})",
                  "Distancia", distancia)
    return Panel(tabla, title=Text(f"Sesión {sesion}"))


def _requisitos(v: Vuelta | None) -> Panel:
    texto = Text(no_wrap=True, overflow="ellipsis")
    if v is None:
        return Panel(Text("Sin vueltas terminadas", "dim"), title="Requisitos")
    marcas = {True: ("✓ ", "green"), False: ("✗ ", "red"), None: ("· ", "dim")}
    for i, (ok, descripcion) in enumerate(requisitos(v)):
        texto.append("\n" if i else "")
        texto.append(*marcas[ok])
        texto.append(descripcion)
    return Panel(texto, title=f"Requisitos, vuelta {v.numero}")


def _eventos(eventos: deque, filas: int) -> Panel:
    texto = Text(no_wrap=True, overflow="ellipsis")
    for i, (hora, estilo, descripcion) in enumerate(list(eventos)[-max(1, filas):]):
        texto.append("\n" if i else "")
        texto.append(f"{hora} ", "dim")
        texto.append(descripcion, estilo)
    return Panel(texto, title="Eventos")


def _pie(monitor: Monitor, vista: Vista) -> Text:
    if vista.entrada is not None:
        return Text.assemble((f" {vista.pregunta}: ", "bold"), vista.entrada, ("█", "blink"),
                             ("  Intro acepta, Esc cancela", "dim"))
    texto = Text.assemble(
        (" q", "bold"), " salir  ", ("c", "bold"),
        " nuestro coche  " if vista.comparar else " equipos  ",
        ("r", "bold"), " por mejor  " if vista.comparar and vista.ranking else " ranking última  ",
        ("p", "bold"), " ajuste última  ", ("e", "bold"), " ajuste próximas  ",
        ("n", "bold"), " anular mejor  " if vista.comparar else " anular vuelta  ", (monitor.etiqueta, "cyan"),
        no_wrap=True, overflow="ellipsis")
    return texto


def _ahora(m: Monitor, t: float) -> Text:
    if m.actual:
        if m.actual.perdida_abierta:
            return Text("línea perdida", "bold red")
        return Text(f"en vuelta {t - m.actual.inicio:.0f} s", "cyan")
    if m.ultimo_mensaje is None or not m.total_mensajes:
        return Text("sin datos", "dim")
    hace = t - m.ultimo_mensaje
    return Text(f"hace {hace:.0f} s" if hace < 120 else f"hace {hace / 60:.0f} min", "dim")


def _visibles(orden: list[tuple], propio: str, filas: int | None) -> list[tuple]:
    """(puesto, (equipo, datos)) de los que caben. El nuestro se ve siempre."""
    puestos = list(enumerate(orden, 1))
    if filas is None or len(puestos) <= filas:
        return puestos
    visibles = puestos[:max(1, filas)]
    if propio not in (equipo for _, (equipo, _) in visibles):
        visibles[-1] = next(p for p in puestos if p[1][0] == propio)
    return visibles


def tabla_ranking(equipos: dict[str, Monitor], propio: str, filas: int, t: float) -> Table:
    """La última vuelta de cada equipo contra la mejor nuestra."""
    orden = clasificar_ultima(equipos, propio)
    nuestra = equipos[propio].mejor
    tabla = Table(expand=True, box=None, pad_edge=False)
    tabla.add_column("#", justify="right", no_wrap=True)
    tabla.add_column("Equipo", ratio=1, no_wrap=True, overflow="ellipsis")
    for nombre in ("Tiempo", "Dif."):
        tabla.add_column(nombre, justify="right", no_wrap=True)
    for nombre in ("Vuelta", "Ahora"):
        tabla.add_column(nombre, no_wrap=True)
    for puesto, (equipo, v) in _visibles(orden, propio, filas):
        m = equipos[equipo]
        diferencia = "" if equipo == propio or None in (v, nuestra) else (
            f"{(v.tiempo_ms - nuestra.tiempo_ms) / 1000:+.2f}")
        cual = "mejor" if equipo == propio else "última"
        tabla.add_row(str(puesto) if v else "—",
                      Text(f"{limpiar(equipo)[:12]} {m.nombre}".strip()),
                      segundos(v.tiempo_ms if v else None), diferencia,
                      f"{cual} (n.º {v.numero})" if v else "—", _ahora(m, t),
                      style="bold green" if equipo == propio else "")
    return tabla


def tabla_equipos(equipos: dict[str, Monitor], propio: str, filas: int | None = None,
                  completa: bool = True, t: float | None = None) -> Table:
    """Clasificación. `t` solo se da en vivo, para mostrar qué hace cada coche."""
    orden = clasificar(equipos)
    puestos = _visibles(orden, propio, filas)
    nuestro = next((r.mejor for equipo, r in orden if equipo == propio), None)

    tabla = Table(expand=True, box=None, pad_edge=False)
    tabla.add_column("#", justify="right", no_wrap=True)
    tabla.add_column("Equipo", ratio=1, no_wrap=True, overflow="ellipsis")
    columnas = ["Mejor", "Dif.", "Media"] + (["Desv."] if completa else []) + ["Compl.", "Pérd./v"]
    columnas += ["Dist.", "Incorr."] if completa else []
    for nombre in columnas:
        tabla.add_column(nombre, justify="right", no_wrap=True)
    if t is not None:
        tabla.add_column("Ahora", no_wrap=True)
    for puesto, (equipo, r) in puestos:
        m = equipos[equipo]
        diferencia = "" if equipo == propio or None in (r.mejor, nuestro) else (
            f"{(r.mejor - nuestro) / 1000:+.2f}")
        fila = [str(puesto) if r.mejor is not None else "—",
                Text(f"{limpiar(equipo)[:12]} {m.nombre}".strip()),
                segundos(r.mejor), diferencia, segundos(r.media)]
        fila += [segundos(r.desviacion)] if completa else []
        fila += [f"{r.completadas}/{r.terminadas}",
                 f"{r.perdidas / r.terminadas:.1f}" if r.terminadas else "—"]
        if completa:
            fila += ["—" if r.distancia_media is None else f"{r.distancia_media:.1f}",
                     str(m.mensajes_invalidos)]
        if t is not None:
            fila.append(_ahora(m, t))
        tabla.add_row(*fila, style="bold green" if equipo == propio else "")
    return tabla


def dibujar(equipos: dict[str, Monitor], vista: Vista, t: float, ancho: int,
            alto: int) -> Layout:
    monitor = equipos[vista.equipo]
    raiz = Layout()
    raiz.split_column(Layout(_cabecera(equipos, vista, t), size=1), Layout(name="cuerpo"),
                      Layout(_pie(monitor, vista), size=1))
    cuerpo = alto - 2
    con_controladores = _vuelta_con_controladores(monitor)
    if vista.comparar:
        alto_eventos = max(3, cuerpo // 3)
        filas = max(1, cuerpo - alto_eventos - 3)
        if vista.ranking:
            titulo = "Ranking: última vuelta de cada equipo, mejor la nuestra (s)"
            tabla = tabla_ranking(equipos, vista.equipo, filas, t)
        else:
            titulo = "Equipos, por mejor vuelta (s, cm)"
            tabla = tabla_equipos(equipos, vista.equipo, filas, ancho >= ANCHO_DOS_COLUMNAS, t)
        raiz["cuerpo"].split_column(
            Layout(Panel(tabla, title=titulo)),
            Layout(_eventos(vista.eventos_equipos, alto_eventos - 2), size=alto_eventos))
        return raiz
    if ancho < ANCHO_DOS_COLUMNAS:
        # Terminal estrecha: lo esencial en una columna.
        partes = [Layout(_actual(monitor, t), size=4),
                  Layout(_resumen(monitor, vista.sesion), size=5)]
        libre = cuerpo - 9
        referencia = ""  # Sin el panel, los ajustes se escriben enteros
        if con_controladores and libre >= ALTO_CONTROLADORES + 6:
            referencia = con_controladores.etiqueta
            partes.append(Layout(_controladores(con_controladores), size=ALTO_CONTROLADORES))
            libre -= ALTO_CONTROLADORES
        if libre >= 14:
            partes.append(Layout(_requisitos(monitor.ultima), size=7))
            libre -= 7
        partes.append(Layout(_tabla_vueltas(monitor, libre - 3, referencia=referencia)))
        raiz["cuerpo"].split_column(*partes)
        return raiz

    izquierda, derecha = Layout(ratio=3), Layout(ratio=2)
    raiz["cuerpo"].split_row(izquierda, derecha)
    partes = [Layout(_resumen(monitor, vista.sesion), size=5),
              Layout(_requisitos(monitor.ultima), size=7)]
    libre = cuerpo - 12
    referencia = ""
    if con_controladores and libre >= ALTO_CONTROLADORES + 3:
        referencia = con_controladores.etiqueta
        partes.append(Layout(_controladores(con_controladores), size=ALTO_CONTROLADORES))
        libre -= ALTO_CONTROLADORES
    izquierda.split_column(
        Layout(_actual(monitor, t), size=4),
        Layout(_tabla_vueltas(monitor, cuerpo - 7, ancho >= ANCHO_TABLA_COMPLETA, referencia)))
    grupos = por_etiqueta(monitor.vueltas)
    recientes = {abreviar_ajuste(ajuste, referencia): r for ajuste, r in list(grupos.items())[-5:]}
    # Un ajuste largo ocupa varias líneas: mejor eso que cortar la velocidad.
    hueco = ancho * 2 // 5 - 4 - ANCHO_COLUMNAS_AJUSTE
    lineas = sum(len(wrap(a or "sin anotar", hueco)) for a in ["Ajuste", *recientes])
    alto_grupos = lineas + 2
    if len(grupos) > 1 and libre - alto_grupos >= 4:
        partes.append(Layout(Panel(tabla_resumen(recientes, False), title="Por ajuste"),
                             size=alto_grupos))
        libre -= alto_grupos
    partes.append(Layout(_eventos(vista.eventos, libre - 2)))
    derecha.split_column(*partes)
    return raiz
