import json
from argparse import Namespace

import pytest
from rich.console import Console

from interfaz import Vista, dibujar, tabla_equipos
from protocolo import interpretar
import telemetria
from sesion import Sesion, leer_historial
from vueltas import (COMPLETADA, INTERRUMPIDA, NULA, Monitor, clasificar, normalizar_ajuste,
                     por_etiqueta, requisitos, resumir)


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
    a = telemetria.Aplicacion(Namespace(equipo="01", etiqueta=""))
    a.sesion = Sesion("prueba", tmp_path)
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
