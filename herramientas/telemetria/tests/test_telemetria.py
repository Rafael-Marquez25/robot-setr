import json
from argparse import Namespace

import pytest
from rich.console import Console

from interfaz import Vista, abreviar_ajuste, dibujar, tabla_equipos
from protocolo import interpretar
import telemetria
from sesion import Sesion, leer_historial, leer_sesion
from vueltas import (COMPLETADA, INTERRUMPIDA, NULA, Monitor, clasificar, clasificar_ultima,
                     normalizar_ajuste, por_etiqueta, requisitos, resumir)


def mensaje(accion, **campos):
    datos = {"team_name": "Robits", "id": "01", "action": accion, **campos}
    return interpretar(json.dumps(datos).encode(), "01")


@pytest.fixture
def monitor():
    m = Monitor()
    m.conexion(True, 0)
    return m


def enviar(m, *eventos):
    for t, accion, campos in eventos:
        msg = mensaje(accion, **campos)
        assert msg.valido, msg.errores
        m.procesar(msg, t)


def vuelta(m, t, ms, distancia=7):
    enviar(m, (t, "START_LAP", {}), *[(t + p / 1000, "PING", {"time": p})
                                      for p in range(0, ms, 4000)],
           (t + ms / 1000, "OBSTACLE_DETECTED", {"distance": distancia}),
           (t + ms / 1000, "END_LAP", {"time": ms}))


@pytest.mark.parametrize("payload", [
    b"hola", b"[]", b"\xff\xfe", b"[" * 100_000,
    b'{"team_name":"R","id":"02","action":"START_LAP"}',
    b'{"team_name":"R","id":"01","action":"VOLAR"}',
    b'{"team_name":"R","id":"01","action":["PING"]}',
    b'{"id":"01","action":"START_LAP"}',
    b'{"team_name":"R","id":"01","action":"END_LAP"}',
    b'{"team_name":"R","id":"01","action":"END_LAP","time":"12"}',
    b'{"team_name":"R","id":"01","action":"END_LAP","time":true}',
    b'{"team_name":"R","id":"01","action":"END_LAP","time":-1}',
    b'{"team_name":"R","id":"01","action":"OBSTACLE_DETECTED","distance":NaN}',
    b'{"team_name":"R","id":"01","action":"VISIBLE_LINE","value":101}',
])
def test_mensajes_incorrectos(payload, monitor):
    msg = interpretar(payload, "01")
    assert not msg.valido
    monitor.procesar(msg, 1)
    assert monitor.mensajes_invalidos == 1 and not monitor.vueltas


def test_no_llegan_secuencias_de_control_a_la_terminal():
    assert "\x1b" not in interpretar(b"\x1b[2Jhola", "01").texto


def test_vuelta_completa_usa_el_tiempo_oficial(monitor):
    vuelta(monitor, 10, 12_500)
    v = monitor.ultima
    assert (v.estado, v.tiempo_ms, v.pings) == (COMPLETADA, 12_500, 4)
    assert [ok for ok, _ in requisitos(v)] == [True, True, True, None, None]


def test_requisitos_incumplidos(monitor):
    enviar(monitor, (0, "START_LAP", {}), (14, "PING", {"time": 14_000}),
           (21, "OBSTACLE_DETECTED", {"distance": 10}), (21, "END_LAP", {"time": 21_000}))
    assert [ok for ok, _ in requisitos(monitor.ultima)][:3] == [False, False, False]


def test_recupera_la_linea(monitor):
    enviar(monitor, (0, "START_LAP", {}), (3, "LINE_LOST", {}), (3, "INIT_LINE_SEARCH", {}),
           (4.5, "LINE_FOUND", {}), (9, "END_LAP", {"time": 9000}))
    v = monitor.ultima
    assert v.estado == COMPLETADA
    assert v.segundos_sin_linea(v.fin) == pytest.approx(1.5)


def test_busqueda_agotada_anula_y_los_ping_no_abren_otra_vuelta(monitor):
    enviar(monitor, (0, "START_LAP", {}), (3, "LINE_LOST", {}))
    monitor.tick(7.9)
    assert monitor.actual
    monitor.tick(8.1)
    assert monitor.ultima.estado == NULA
    enviar(monitor, (12, "PING", {"time": 12_000}), (60, "PING", {"time": 60_000}))
    assert len(monitor.vueltas) == 1 and monitor.actual is None
    vuelta(monitor, 70, 10_000)
    assert [v.estado for v in monitor.vueltas] == [NULA, COMPLETADA]


def test_end_lap_tardio_no_revalida_una_nula(monitor):
    enviar(monitor, (0, "START_LAP", {}), (3, "LINE_LOST", {}), (10, "END_LAP", {"time": 10_000}))
    v = monitor.ultima
    assert len(monitor.vueltas) == 1
    assert (v.estado, v.tiempo_ms) == (NULA, 10_000)
    assert resumir(monitor.vueltas).mejor is None


def test_reinicio_y_duplicado_de_start_lap(monitor):
    enviar(monitor, (0, "START_LAP", {}), (0.2, "START_LAP", {}))
    assert len(monitor.vueltas) == 1
    enviar(monitor, (5, "START_LAP", {}))
    assert monitor.vueltas[0].estado == INTERRUMPIDA and monitor.actual.numero == 2


def test_silencio_del_coche(monitor):
    enviar(monitor, (0, "START_LAP", {}))
    monitor.tick(16)
    assert monitor.ultima.estado == INTERRUMPIDA


def test_corte_propio_no_anula_la_vuelta(monitor):
    enviar(monitor, (0, "START_LAP", {}), (3, "LINE_LOST", {}))
    monitor.conexion(False, 4)
    monitor.tick(30)
    monitor.conexion(True, 31)
    monitor.tick(31.1)
    assert monitor.actual and monitor.actual.parcial
    enviar(monitor, (32, "END_LAP", {"time": 18_000}))
    assert monitor.ultima.tiempo_ms == 18_000


def test_arranque_a_mitad_de_vuelta(monitor):
    enviar(monitor, (100, "PING", {"time": 8000}), (102, "END_LAP", {"time": 10_000}))
    v = monitor.ultima
    assert len(monitor.vueltas) == 1
    assert v.parcial and v.inicio == 92 and v.tiempo_ms == 10_000


def test_anular_a_mano(monitor):
    vuelta(monitor, 0, 9000)
    monitor.alternar_nula()
    assert resumir(monitor.vueltas).completadas == 0
    monitor.alternar_nula()
    assert resumir(monitor.vueltas).mejor == 9000


def test_resumen_etiquetas_e_historial(monitor, tmp_path):
    vuelta(monitor, 0, 10_000)
    vuelta(monitor, 20, 12_000)
    monitor.etiqueta = "KP=0.30"
    vuelta(monitor, 40, 9000)
    enviar(monitor, (60, "START_LAP", {}), (61, "LINE_LOST", {}))
    monitor.tick(70)
    grupos = por_etiqueta(monitor.vueltas)
    assert (grupos[""].media, grupos[""].mejor) == (11_000, 10_000)
    assert grupos[""].desviacion == pytest.approx(1414.2, abs=0.1)
    assert (grupos["KP=0.30"].completadas, grupos["KP=0.30"].terminadas) == (1, 2)
    otro = Monitor()
    otro.conexion(True, 0)
    vuelta(otro, 0, 8000)
    Sesion("a", tmp_path).guardar_vueltas({"01": monitor, "02": otro})
    historial = leer_historial(tmp_path)
    assert por_etiqueta(historial["01"].vueltas) == grupos
    assert resumir(historial["02"].vueltas).mejor == 8000


@pytest.mark.parametrize("ancho,alto", [(80, 24), (100, 24), (140, 40), (40, 8)])
def test_dibuja_en_varios_tamanos(monitor, ancho, alto):
    consola = Console(width=ancho, height=alto, record=True, file=open("/dev/null", "w"))
    vista = Vista("/SETR/2026/01/", equipo="01")
    equipos = {"01": monitor, "[/x]": Monitor()}
    consola.print(dibujar(equipos, vista, 0, ancho, alto))
    vuelta(monitor, 0, 10_000)
    monitor.etiqueta = "[/rojo] KP"  # No debe interpretarse como formato
    vuelta(monitor, 20, 11_000)
    enviar(monitor, (40, "START_LAP", {}), (41, "LINE_LOST", {}))
    vista.entrada = "[/x]"
    consola.print(dibujar(equipos, vista, 42, ancho, alto))
    if ancho >= 80:
        assert "10.00" in consola.export_text()
    vista.entrada, vista.comparar = None, True
    consola.print(dibujar(equipos, vista, 43, ancho, alto))
    if ancho >= 80:
        assert "línea perdida" in consola.export_text()


@pytest.mark.parametrize("texto,esperado", [
    ("0.240 0.45", "KP=0.24 KD=0.45"), ("0,240 0,45 185", "KP=0.24 KD=0.45 V=185"),
    ("0.24 0 0.45 185", "KP=0.24 KI=0 KD=0.45 V=185"), ("vel=185 kp=0.24", "KP=0.24 V=185"),
    ("KP=1 KP=2", "KP=1 KP=2"), ("KP=0.24 185", "KP=0.24 185"),
    ("kp=0.24  KD=0.450", "KP=0.24 KD=0.45"), ("KD=0.45 KP=0.24", "KP=0.24 KD=0.45"),
    ("nan 1", "nan 1"), (" ruedas  limpias ", "ruedas limpias"), ("", ""),
])
def test_normalizar_ajuste(texto, esperado):
    assert normalizar_ajuste(texto) == esperado


@pytest.fixture
def app(tmp_path):
    a = telemetria.Aplicacion(Namespace(equipo="01", etiqueta=""), Sesion("prueba", tmp_path))
    a.atender("conectado", 0, None)
    return a


def recibir(app, t, equipo, accion, retenido=False, **campos):
    datos = {"team_name": f"Equipo {equipo}", "id": equipo, "action": accion, **campos}
    app.atender("mensaje", t, (f"/SETR/2026/{equipo}/", json.dumps(datos).encode(), retenido))


def test_vueltas_simultaneas_no_se_mezclan(app):
    recibir(app, 0, "01", "START_LAP")
    recibir(app, 1, "02", "START_LAP")
    recibir(app, 2, "02", "LINE_LOST")
    recibir(app, 9, "02", "END_LAP", time=8000)
    recibir(app, 10, "01", "END_LAP", time=10_000)
    recibir(app, 10, "03", "START_LAP", retenido=True)
    assert set(app.equipos) == {"01", "02"}
    assert app.monitor.ultima.perdidas == [] and app.monitor.ultima.tiempo_ms == 10_000
    assert app.equipos["02"].ultima.estado == NULA
    assert app.equipos["02"].nombre == "Equipo 02"
    recibir(app, 20, "04", "END_LAP", time=9000)
    recibir(app, 20, "05", "PING", time=0)
    assert [e for e, _ in clasificar(app.equipos)] == ["04", "01", "02", "05"]


def test_ranking_ultima_vuelta_y_la_mejor_nuestra(app):
    # (equipo, tiempos): el nuestro cuenta con 9000 y los demás con la última.
    for equipo, tiempos in (("01", (9000, 12000)), ("02", (8000, 10000)), ("03", (11000, 8500))):
        for i, ms in enumerate(tiempos):
            recibir(app, i * 100, equipo, "START_LAP")
            recibir(app, i * 100 + ms / 1000, equipo, "END_LAP", time=ms)
    recibir(app, 200, "02", "START_LAP")  # En curso: no cuenta
    recibir(app, 200, "04", "START_LAP")  # Sin tiempo: al final
    orden = [(e, v and v.tiempo_ms) for e, v in clasificar_ultima(app.equipos, "01")]
    assert orden == [("03", 8500), ("01", 9000), ("02", 10000), ("04", None)]

    def pantalla(ancho=100):
        consola = Console(width=ancho, height=24, record=True, file=open("/dev/null", "w"))
        consola.print(dibujar(app.equipos, app.vista, 201, ancho, 24))
        return consola.export_text()

    app.pulsar("r")
    for ancho in (80, 100, 140):
        texto = pantalla(ancho)
        assert "Ranking" in texto and "puesto 2 de 3" in texto
        assert "mejor (n.º 1)" in texto and "última (n.º 2)" in texto
        assert "-0.50" in texto and "+1.00" in texto
    app.pulsar("r")
    assert app.vista.comparar and "por mejor vuelta" in pantalla()
    app.pulsar("rc")
    assert not app.vista.comparar and not app.vista.ranking


def test_anotar_pid_de_la_ultima_vuelta(app):
    app.pulsar("p")  # Sin vueltas no pregunta
    assert app.vista.entrada is None
    recibir(app, 10, "01", "END_LAP", time=10_000)
    app.pulsar("p0.24 ")
    recibir(app, 30, "01", "END_LAP", time=9000)  # Acaba otra mientras se escribe
    app.pulsar("0.45 185\r")
    primera, segunda = app.monitor.vueltas
    assert (primera.etiqueta, segunda.etiqueta) == ("KP=0.24 KD=0.45 V=185", "")
    app.pulsar("p\r")  # Vacío repite el anterior
    assert segunda.etiqueta == "KP=0.24 KD=0.45 V=185"
    app.pulsar("p9 9")
    app.pulsar("\x1b")
    assert segunda.etiqueta == "KP=0.24 KD=0.45 V=185" and app.monitor.etiqueta == ""


def test_el_registro_conserva_el_json_en_varias_lineas(app):
    original = '{\n  "team_name": "x",\n  "id": "6",\n  "action": "START_LAP"\n}'
    app.atender("mensaje", 1, ("/SETR/2026/6/", original.encode(), False))
    assert app.equipos["6"].actual
    assert json.loads(app.sesion.mensajes.read_text())["mensaje"] == original


def test_anotar_ignora_las_vueltas_de_otros(app):
    recibir(app, 10, "02", "END_LAP", time=10_000)
    app.pulsar("p")
    assert app.vista.entrada is None


def test_el_nuestro_se_ve_aunque_no_quepan_todos(app):
    for n in range(2, 12):
        recibir(app, 10, f"{n:02}", "END_LAP", time=9000)
    recibir(app, 10, "01", "END_LAP", time=15_000)
    consola = Console(width=80, record=True, file=open("/dev/null", "w"))
    consola.print(tabla_equipos(app.equipos, "01", 3, False, 11))
    texto = consola.export_text()
    assert "11  01 Equipo 01" in texto and "03 Equipo 03" in texto and "04 Equipo" not in texto


@pytest.mark.parametrize("ancho", [80, 100, 110, 120, 160])
def test_la_velocidad_no_se_corta(app, ancho):
    for n, velocidad in enumerate((185, 200), 1):
        app.monitor.etiqueta = f"KP=0.245 KD=0.455 V={velocidad}"
        recibir(app, 20 * n, "01", "END_LAP", time=10_000)
    consola = Console(width=ancho, height=40, record=True, file=open("/dev/null", "w"))
    consola.print(dibujar(app.equipos, app.vista, 50, ancho, 40))
    texto = consola.export_text().rpartition(" q salir")[0]  # Sin el pie
    veces = 1 if ancho < 100 else 2  # Tabla de vueltas y panel "Por ajuste"
    assert texto.count("V=185") == veces and texto.count("V=200") == veces


def ajuste(app, t, payload, equipo="01", retenido=False):
    app.atender("mensaje", t, (f"/SETR/2026/{equipo}/ajuste", payload, retenido))


def test_el_coche_anota_su_ajuste(app):
    valido = b'{"kp":0.24,"kd":0.45,"speed":185}'
    app.monitor.etiqueta = "a mano"
    ajuste(app, 0, valido)  # Sin vuelta en curso no se aplica a nada
    assert not app.monitor.vueltas
    recibir(app, 1, "01", "START_LAP")
    for malo in (b"hola", b"[]", b'{"kp":0.24,"kd":0.45}', b'{"kp":"1","kd":1,"speed":1}'):
        ajuste(app, 2, malo)
    ajuste(app, 2, valido, retenido=True)
    assert app.monitor.actual.etiqueta == "a mano"
    ajuste(app, 2, valido)
    recibir(app, 11, "01", "END_LAP", time=10_000)
    assert app.monitor.ultima.etiqueta == normalizar_ajuste("0.24 0.45 185")
    recibir(app, 20, "01", "START_LAP")  # La siguiente no hereda el del coche
    assert app.monitor.actual.etiqueta == "a mano"
    assert set(app.equipos) == {"01"} and app.monitor.mensajes_invalidos == 0


def test_anular_una_vuelta_concreta(app):
    app.pulsar("n")  # Sin vueltas no pregunta
    assert app.vista.entrada is None
    for t, ms in ((20, 1000), (40, 9000), (60, 10_000)):
        recibir(app, t, "01", "END_LAP", time=ms)
    recibir(app, 70, "01", "START_LAP")
    app.pulsar("n1\r")
    assert [v.estado for v in app.monitor.vueltas[:3]] == [NULA, COMPLETADA, COMPLETADA]
    assert resumir(app.monitor.vueltas).mejor == 9000
    for mala in ("9", "4", "x", "0"):  # La 4 está en curso
        app.pulsar(f"n{mala}\r")
        assert app.vista.entrada == "" and mala in app.vista.pregunta
        app.pulsar("\x1b")
    assert [v.estado for v in app.monitor.vueltas[:3]] == [NULA, COMPLETADA, COMPLETADA]
    app.pulsar("n1\r")  # Se puede deshacer
    assert app.monitor.vueltas[0].estado == COMPLETADA
    app.pulsar("n")
    recibir(app, 80, "01", "END_LAP", time=10_000)  # Acaba otra mientras se pregunta
    app.pulsar("\r")
    assert [v.estado for v in app.monitor.vueltas[2:]] == [NULA, COMPLETADA]
    app.pulsar("n\x1b")
    app.pulsar("\x1b")
    app.pulsar("p1 2 3\r")  # Tras cancelar, `p` sigue anotando
    assert app.monitor.vueltas[3].etiqueta == "KP=1 KD=2 V=3"


def test_anular_la_mejor_de_otro_equipo(app, tmp_path):
    app.pulsar("cn")  # Sin vueltas no pregunta
    assert app.vista.entrada is None
    for t, equipo, ms in ((20, "6", 1954), (40, "6", 10_782), (50, "08", 5122), (60, "01", 8583)):
        recibir(app, t, equipo, "END_LAP", time=ms)

    def orden():
        return [(e, r.mejor) for e, r in clasificar(app.equipos)]

    app.pulsar("n")
    assert "6, 1.95 s" in app.vista.pregunta
    recibir(app, 80, "6", "END_LAP", time=1000)  # Otra mejor mientras se pregunta: no es esa
    app.pulsar("\r")
    assert [v.estado for v in app.equipos["6"].vueltas] == [NULA, COMPLETADA, COMPLETADA]
    app.pulsar("n6\r")
    app.pulsar("n8\r")  # Sin el cero inicial
    assert orden() == [("01", 8583), ("6", 10_782), ("08", None)]
    for mala in ("99", "08", "6 9", "6 x", "x 1"):
        app.pulsar(f"n{mala}\r")
        assert app.vista.entrada == "" and mala in app.vista.pregunta
        app.pulsar("\x1b")
    assert orden() == [("01", 8583), ("6", 10_782), ("08", None)]

    app.sesion.guardar_vueltas(app.equipos)
    assert leer_sesion(app.sesion.csv)["6"].mejor.tiempo_ms == 10_782  # Sigue anulada al reabrir

    app.pulsar("n08 1\r")  # Se puede deshacer
    assert orden()[0] == ("08", 5122)
    app.pulsar("cn\r")  # Fuera de la comparativa, `n` sigue siendo para las nuestras
    assert app.monitor.ultima.estado == NULA


def test_recuperar_la_unica_vuelta_anulada(app):
    recibir(app, 20, "08", "END_LAP", time=5122)
    app.pulsar("cn\r")
    assert app.equipos["08"].mejor is None
    app.pulsar("n\r")  # No hay ninguna que proponer
    assert app.vista.entrada == ""
    app.pulsar("08 1\r")
    assert app.equipos["08"].mejor.tiempo_ms == 5122


def test_retomar_una_sesion(app, tmp_path):
    ahora = telemetria.time.monotonic()
    recibir(app, ahora - 30, "01", "END_LAP", time=1065)
    recibir(app, ahora - 20, "01", "START_LAP")
    for t, accion in ((-19, "LINE_LOST"), (-16, "LINE_FOUND"), (-15, "LINE_LOST"),
                      (-14, "LINE_FOUND")):
        recibir(app, ahora + t, "01", accion)
    recibir(app, ahora - 10, "01", "OBSTACLE_DETECTED", distance=6)
    recibir(app, ahora - 10, "01", "END_LAP", time=10_000)
    recibir(app, ahora - 9, "02", "END_LAP", time=9000)
    recibir(app, ahora, "01", "START_LAP")  # En curso: no se guarda
    app.sesion.guardar_vueltas(app.equipos)
    antes = app.sesion.csv.read_text()

    sesion = Sesion("prueba", tmp_path)
    otra = telemetria.Aplicacion(Namespace(equipo="01", etiqueta=""), sesion,
                                 leer_sesion(sesion.csv))
    otra.sesion.guardar_vueltas(otra.equipos)
    assert sesion.csv.read_text() == antes  # No se pierde nada al abrir y guardar
    assert requisitos(otra.monitor.ultima) == requisitos(app.monitor.ultima)
    otra.atender("conectado", ahora, None)
    otra.pulsar("n1\r")
    recibir(otra, ahora + 5, "01", "START_LAP")
    assert [v.numero for v in otra.monitor.vueltas] == [1, 2, 3]
    assert otra.monitor.vueltas[0].estado == NULA
    assert resumir(otra.monitor.vueltas).mejor == 10_000
    assert otra.equipos["02"].ultima.tiempo_ms == 9000


def test_lee_los_csv_sin_peor_perdida(tmp_path):
    ruta = tmp_path / "a.csv"
    ruta.write_text(
        "equipo,nombre,vuelta,hora,etiqueta,estado,motivo,tiempo_ms,perdidas,segundos_sin_linea,"
        "distancia_cm,linea_visible,pings,parcial\n"
        "01,Robits,1,2026-12-15T14:30:22,,completada,,9341,2,3.0,9,,3,0\n")
    v = leer_sesion(ruta)["01"].ultima
    assert v.segundos_sin_linea(0) == 3 and len(v.perdidas) == 2


def test_elegir_sesion(tmp_path):
    def elegir(sesion=None, nueva=None, host=telemetria.SERVIDOR):
        return telemetria.elegir_sesion(Namespace(sesion=sesion, nueva=nueva, host=host), tmp_path)

    assert elegir()[1] is False
    for i, nombre in enumerate(("z", "a")):
        ruta = tmp_path / f"{nombre}.csv"
        ruta.touch()
        telemetria.os.utime(ruta, (i, i))
    assert elegir() == ("a", True)  # La más reciente, no la última por nombre
    assert elegir(sesion="z") == ("z", True)
    assert elegir(nueva="b") == ("b", False)
    assert elegir(nueva="")[1] is False and elegir(host="localhost")[1] is False
    for mal in ({"sesion": "x"}, {"nueva": "a"}):
        with pytest.raises(ValueError):
            elegir(**mal)


def test_una_sesion_no_se_abre_dos_veces(tmp_path):
    primera, segunda = Sesion("a", tmp_path), Sesion("a", tmp_path)
    assert primera.bloquear() and not segunda.bloquear()


AJUSTE = {"recta": [0.133, 0.1, 170], "suave": [0.115, 0.12, 160], "cerrada": [0.14, 0.1, 150],
          "cambio": [300, 600, 400, 50, 150, 100]}
ETIQUETA = "R=0.133/0.1/170 S=0.115/0.12/160 C=0.14/0.1/150 M=300/600/400/50/150/100"


def test_ajuste_de_los_tres_controladores(app):
    recibir(app, 1, "01", "START_LAP")
    for cambio in ({"suave": None}, {"cerrada": [1, 2]}, {"recta": ["1", 2, 3]},
                   {"cambio": [1, 2, 3]}):
        ajuste(app, 2, json.dumps(AJUSTE | cambio).encode())
        assert app.monitor.actual.etiqueta == ""
    ajuste(app, 2, json.dumps(AJUSTE).encode())
    recibir(app, 11, "01", "END_LAP", time=10_000)
    assert app.monitor.ultima.etiqueta == ETIQUETA == normalizar_ajuste(ETIQUETA)
    app.sesion.guardar_vueltas(app.equipos)
    assert leer_sesion(app.sesion.csv)["01"].ultima.etiqueta == ETIQUETA
    app.pulsar("p")
    assert len(app.vista.pregunta) < 70  # Lo que se escribe debe verse
    app.pulsar("\r")
    assert app.monitor.ultima.etiqueta == ETIQUETA


def test_abreviar_ajuste():
    otro = ETIQUETA.replace("/160", "/165")
    assert abreviar_ajuste(ETIQUETA, ETIQUETA) == "actual"
    assert abreviar_ajuste(otro, ETIQUETA) == "S=0.115/0.12/165"
    assert abreviar_ajuste(otro, "") == otro
    assert abreviar_ajuste("KP=1 KD=2 V=3", ETIQUETA) == "KP=1 KD=2 V=3"


@pytest.mark.parametrize("ancho,alto", [(80, 24), (100, 24), (100, 40), (120, 40), (160, 40)])
def test_se_ven_los_tres_controladores(app, ancho, alto):
    for n, velocidad in enumerate((165, 160), 1):
        recibir(app, 20 * n, "01", "START_LAP")
        ajuste(app, 20 * n, json.dumps(AJUSTE | {"suave": [0.115, 0.125, velocidad]}).encode())
        recibir(app, 20 * n + 10, "01", "END_LAP", time=10_000)
    consola = Console(width=ancho, height=alto, record=True, file=open("/dev/null", "w"))
    consola.print(dibujar(app.equipos, app.vista, 50, ancho, alto))
    texto = consola.export_text()
    for valor in ("0.133", "170", "0.115", "0.125", "160", "0.14", "150", "<150/100ms",
                  ">300 <400/50ms", ">600", "actual", "S=0.115/"):
        assert valor in texto, valor
    assert not any("S=" in linea and "…" in linea for linea in texto.splitlines()
                   if "ajuste R=" not in linea)  # El evento sí se corta
