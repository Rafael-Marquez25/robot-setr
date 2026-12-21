# coche-setr

Práctica 4 de SETR, **FollowLine IoT**. Equipo **Robits** (ID `01`): Rafael Márquez y David Martín.

Reparto del equipo:

- **David**: sensores IR, control de motores, LED, búsqueda de línea y estructura FreeRTOS del UNO.
- **Rafa**: el ESP32 completo (Wi‑Fi, MQTT, eventos y PING), el ultrasonidos, la parada por obstáculo y
  la herramienta de telemetría.
- **Juntos**: protocolo serie, integración, pruebas en pista y examen.

---

## Índice

- [coche-setr](#coche-setr)
  - [Índice](#índice)
  - [2. Protocolo serie UNO ↔ ESP32](#2-protocolo-serie-uno--esp32)
  - [3. ESP32: Wi‑Fi, MQTT y eventos](#3-esp32-wifi-mqtt-y-eventos)
    - [3.1 Conexión](#31-conexión)
    - [3.2 Flujo de una vuelta](#32-flujo-de-una-vuelta)
    - [3.3 ¿FreeRTOS en el ESP32?](#33-freertos-en-el-esp32)
    - [3.4 Ejemplo de mensajes](#34-ejemplo-de-mensajes)
  - [4. UNO: ultrasonidos, parada y cola serie con FreeRTOS](#4-uno-ultrasonidos-parada-y-cola-serie-con-freertos)
    - [4.1 Tareas](#41-tareas)
    - [4.2 Cola de eventos serie](#42-cola-de-eventos-serie)
    - [4.3 Ultrasonidos](#43-ultrasonidos)
    - [4.4 Parada a 5–8 cm](#44-parada-a-58-cm)
  - [5. Experimento: tres controladores PD](#5-experimento-tres-controladores-pd)
  - [6. Herramienta de telemetría (hecha con IA)](#6-herramienta-de-telemetría-hecha-con-ia)
  - [7. Resultados](#7-resultados)
    - [7.1 Evolución del ajuste](#71-evolución-del-ajuste)
    - [7.2 Ajuste final (17/12, 31 vueltas completadas)](#72-ajuste-final-1712-31-vueltas-completadas)

---

## 2. Protocolo serie UNO ↔ ESP32

Lo acordamos entre los dos. David hizo el lado del UNO y yo lo adapté al ESP32. Ambas placas
comparten el mismo `protocol.h`.

| Parámetro | Valor |
|---|---|
| Velocidad y formato | 9600 baudios, 8N1. El switch S1 debe estar en **CAM** |
| Pines | UNO: `Serial` (0/1). ESP32: `Serial2`, RX = GPIO33, TX = GPIO4 |
| Trama | `{CODIGO}` o `{CODIGO:valor}`, hasta 16 caracteres entre llaves |
| Valor | Entero sin signo en decimal |

| Sentido | Trama | Significado | Mensaje MQTT que publica el ESP32 |
|---|---|---|---|
| ESP → UNO | `{GO}` | Permiso para arrancar | (se envía después de `START_LAP`) |
| UNO → ESP | `{ACK}` | El UNO ha recibido el `GO` | (solo se registra en el monitor serie) |
| UNO → ESP | `{LL}` | Línea perdida | `LINE_LOST` |
| UNO → ESP | `{SS}` | Empieza la búsqueda de línea | `INIT_LINE_SEARCH` |
| UNO → ESP | `{SE}` | Termina la búsqueda de línea | `STOP_LINE_SEARCH` |
| UNO → ESP | `{LF}` | Línea encontrada | `LINE_FOUND` |
| UNO → ESP | `{OB:cm}` | Obstáculo, distancia en cm con el coche parado | `OBSTACLE_DETECTED` con `distance` |
| UNO → ESP | `{EL}` | Fin de vuelta | `END_LAP` con `time` |
| UNO → ESP | `{VL:décimas}` | % de lecturas IR con línea, ×10 (`964` = 96,4 %) | `VISIBLE_LINE` con `value` |

El porcentaje viaja en décimas como entero para no enviar números con decimales por el puerto serie. El
ESP32 lo divide entre 10 al construir el JSON.

**Lectura robusta** (`serial_link_read`, en las dos placas): la trama se reconstruye carácter a
carácter, así que puede llegar partida en varias lecturas. Cada `{` reinicia la trama. Una trama demasiado
larga se descarta y, en el ESP32, también una con caracteres no imprimibles. El receptor sigue funcionando
y se sincroniza con la siguiente `{`. Además, el ESP32 comprueba el contenido: valor numérico, sin
desbordamiento, `OB` mayor que 0 y `VL` de 0 a 1000. Si no es válida, la descarta y escribe
`Trama serie inválida` en el monitor serie.

---

## 3. ESP32: Wi‑Fi, MQTT y eventos

Código: [`firmware_esp/`](firmware_esp/).

### 3.1 Conexión

- **Wi‑Fi**: eduroam con WPA2-Enterprise (PEAP). Las credenciales, el ID y el nombre del equipo están en
  `firmware_esp/password.h`, que git ignora (`*password.h`). Si no se definen `MQTT_TEAM_ID` y
  `MQTT_TEAM_NAME`, la compilación falla con un mensaje claro.
- **MQTT**: Adafruit MQTT contra `193.147.79.117:21883`, topic `/SETR/2026/01/`.
- **Mantenimiento sin bloqueos** (`maintain_connection`): reintenta el Wi‑Fi cada 10 s y el MQTT cada
  0,5 s, con 1 s de timeout de conexión TCP. Si pasa un minuto sin actividad, envía un `PINGREQ` MQTT
  para que el broker no cierre la sesión mientras el coche espera.

### 3.2 Flujo de una vuelta

- **`START_LAP` una sola vez** (`try_start_lap`): solo se intenta con Wi‑Fi y MQTT listos. Si la
  publicación falla, no se repite, porque podría duplicar el inicio. El ESP32 se queda sin enviar `GO`
  y hay que reiniciarlo, así que el coche nunca arranca sin haber anunciado la vuelta.
- **Tiempo de vuelta**: se toma `millis()` justo antes de publicar `START_LAP`. `END_LAP.time` se
  calcula en cuanto llega `{EL}` y queda fijo, así que, si la publicación hay que reintentarla, el tiempo
  no aumenta.
- **PING cada 4 s, sin esperas bloqueantes**: un temporizador hardware (TimerOne, periodo de 4 000 000 µs)
  solo activa un flag desde la interrupción. El `loop()` lo atiende y publica `PING` con el tiempo
  transcurrido desde `START_LAP`. Se publican con QoS 0 porque son periódicos y no hace falta
  confirmarlos. El temporizador se detiene al cerrar la vuelta.
- **Cola de eventos con reenvío** (`queue_event` y `publish_pending_events`): los eventos del UNO entran
  en una cola circular de 64. Se publican en orden, uno por pasada del `loop()`, con QoS 1. Cada uno solo
  sale de la cola cuando llega el `PUBACK`. Si MQTT se corta a mitad de vuelta, los eventos esperan y se
  envían al reconectar. El último hueco se reserva para `END_LAP`, porque sin él la vuelta no vale.
  Los eventos que llegan antes de `START_LAP`, restos de un reinicio, se ignoran.
- **Búfer de recepción serie de 2048 bytes**, para no perder tramas del UNO mientras una conexión o
  publicación MQTT ocupa el `loop()`.

### 3.3 ¿FreeRTOS en el ESP32?

En el ESP32 no creamos tareas propias. El core Arduino del ESP32 ya ejecuta `setup()` y `loop()`
dentro de una tarea de FreeRTOS (`loopTask`). Nuestro `loop()` está escrito para no bloquearse nunca:
reintentos por tiempo, un evento por pasada y el PING activado por interrupción. FreeRTOS con prioridades
y periodos lo usamos donde importa para la nota y el control.

### 3.4 Ejemplo de mensajes

Captura de nuestra mejor vuelta (17/12, 8,601 s), sacada del log de la herramienta de telemetría:

```
18:10:54.011 {"team_name":"Robits","id":"01","action":"START_LAP"}
18:10:54.011 {"team_name":"Robits","id":"01","action":"PING","time":0}
18:10:57.957 {"team_name":"Robits","id":"01","action":"LINE_LOST"}
18:10:58.335 {"team_name":"Robits","id":"01","action":"PING","time":4290}
18:10:58.460 {"team_name":"Robits","id":"01","action":"INIT_LINE_SEARCH"}
18:10:58.460 {"team_name":"Robits","id":"01","action":"STOP_LINE_SEARCH"}
18:10:58.461 {"team_name":"Robits","id":"01","action":"LINE_FOUND"}
   ... (dos pérdidas más, recuperadas en menos de 0,3 s)
18:11:02.024 {"team_name":"Robits","id":"01","action":"PING","time":8000}
18:11:02.664 {"team_name":"Robits","id":"01","action":"OBSTACLE_DETECTED","distance":6}
18:11:02.664 {"team_name":"Robits","id":"01","action":"END_LAP","time":8601}
18:11:02.664 {"team_name":"Robits","id":"01","action":"VISIBLE_LINE","value":96.4}
```

El campo `time` del PING es el tiempo real en que se publica. En el 95 % de los PING del 17/12
(125 de 131) se desvía menos de 100 ms de su múltiplo de 4 s. Cuando coincide con una ráfaga de eventos
puede retrasarse algo más, hasta 0,4 s, como el de 4290 ms de la captura.

---

## 4. UNO: ultrasonidos, parada y cola serie con FreeRTOS

Código: [`firmware_uno/`](firmware_uno/). Usa la biblioteca **Arduino_FreeRTOS** (Richard Barry).

### 4.1 Tareas

| Tarea | Prioridad | Periodo | Pila | Qué hace | Autor |
|---|---|---|---|---|---|
| `line_task` | 3 (la más alta) | 30 ms | 192 | IR → error → PD → motores, LED, pérdida y búsqueda de línea, conteo para `VISIBLE_LINE` | David |
| `obstacle_task` | 2 | 1 tick (~16 ms) | 160 | Ultrasonidos, parada y eventos de fin | Rafa (ajuste final de parada con David) |
| `serial_task` | 1 | 30 ms | 160 | Recibe `GO` y es la única que escribe en el puerto serie | Rafa (cola) y David (recepción) |

Todas usan `xTaskDelayUntil`, así que el periodo no acumula deriva. El seguimiento de línea tiene la
máxima prioridad porque es lo que no puede retrasarse. La comunicación, que tolera esperas, va al final.

### 4.2 Cola de eventos serie

Al principio cada tarea escribía directamente en `Serial`. Con FreeRTOS, dos tareas podían mezclar sus
tramas en el puerto, y la de línea se bloqueaba esperando a la UART.

- `send_event()` y `send_event_value()` solo meten `{código, valor}` en una **cola de FreeRTOS**
  (`xQueueCreate`, 8 huecos) con **espera 0**. Una tarea de control nunca se bloquea por avisar.
- `serial_task` vacía la cola en cada periodo y es la **única que escribe** en el puerto. Las tramas
  nunca se mezclan.

### 4.3 Ultrasonidos

Clase `Ultrasounds` (`Ultrasounds.h/.cpp`, pines TRIG 13 y ECHO 12):

- Pulso de 10 µs y `pulseIn` con **timeout de 5 ms**. Una lectura sin eco
  termina a tiempo y devuelve `false`, así que se marca como inválida en vez de parecer un obstáculo.
  También se descartan las lecturas por debajo de 2 cm.
- Distancia = duración × 0,0343 / 2.
- Se probó antes con regla en `test/test_ultrasonidos` (5, 8 y 15 cm, y sin eco).

### 4.4 Parada a 5–8 cm

La wiki exige parar entre 5 y 8 cm del obstáculo, con un 1 % de penalización por cada cm fuera de rango.
Con el PWM de carrera (~190), el coche recorre bastante distancia entre medidas y mientras frena:

1. `obstacle_task` mide en cada tick (~16 ms). Con 64 ms el coche avanzaba unos 6 cm entre dos medidas
   y no conseguía parar dentro del rango.
2. Decide parar al leer **≤ 13 cm**. Pone `race_finished = true`, que también detiene `line_task`, y
   para los motores. La inercia lo lleva hasta el rango de 5–8 cm.
3. Sigue midiendo hasta que dos medidas seguidas difieren menos de 0,4 cm (como mucho ~320 ms). Envía
   esa **distancia real con el coche quieto**, no la del momento de la detección.
4. Orden de envío: `{OB:cm}` → `{EL}` → `{VL:…}`. `VISIBLE_LINE` va después de `END_LAP` para que su
   publicación no alargue el tiempo oficial.

---

## 5. Experimento: tres controladores PD

El 17/12 por la mañana probé a mejorar el seguimiento de línea, que es la parte de David (commits
`6475630`, `4be84bd`, `376b70f` y `377c8c3`):

- Separé el giro de búsqueda del PD.
- Dividí el control en **tres modos con histéresis**: recta, curva suave y curva cerrada. Cada uno
  tenía su `KP`, `KD` y velocidad, y se cambiaba de modo según el error y durante cuánto tiempo se
  mantenía.
- Hice que el coche publicara su ajuste en `/SETR/2026/01/ajuste` al empezar cada vuelta, para que la
  telemetría etiquetara las vueltas automáticamente.

**Resultado**: según la telemetría, con estos modos las vueltas eran de 10,0 a 11,2 s, con 7 a 12
pérdidas de línea. Con un único PD bien ajustado se hacían 9,1 s. David lo revirtió (`6af07a3`) y
seguimos afinando el PD único, que es el que lleva el firmware final (`KP 0.10`, `KD 0.19265`,
`BASE_SPEED 189`). La conclusión fue que, en este circuito, cambiar de controlador en las transiciones
introducía más oscilación de la que quitaba.

---

## 6. Herramienta de telemetría (hecha con IA)

Código y manual completo: [`herramientas/telemetria/`](herramientas/telemetria/README.md).

La desarrollé con ayuda de IA (**Claude**) como herramienta de apoyo a la práctica. Es una **TUI** en
Python (`paho-mqtt` y `rich`) que se suscribe a `/SETR/2026/+/` del broker de la asignatura. **Solo
escucha y nunca publica.** La usamos en todas las sesiones de pruebas para ajustar el coche con datos
en lugar de con cronómetro.

![Captura de la herramienta de telemetría](docs/telemetria.png)
<!-- TODO: añadir la captura en docs/telemetria.png -->

Qué hace:

- **Reconstruye cada vuelta** a partir de los mensajes MQTT: tiempo oficial (`END_LAP.time`),
  cronómetro en vivo, número de pérdidas de línea y tiempo sin línea, peor pérdida, distancia de parada,
  `VISIBLE_LINE` y PING recibidos.
- **Comprueba los requisitos de la wiki** en vivo: vuelta de 20 s o menos, parada a 5–8 cm, PING cada
  4 s y recuperación de la línea en 5 s o menos.
- **Valida el JSON** de cada mensaje con el formato de la wiki (`team_name`, `id`, `action` y sus campos)
  y cuenta los incorrectos.
- **Clasifica las vueltas**: completada, nula (más de 5 s sin línea o anulada a mano) o interrumpida (sin
  `END_LAP` o 15 s sin mensajes).
- **Etiqueta cada vuelta con su ajuste** (`KP`, `KD` y velocidad) y agrupa las del mismo ajuste con su
  mejor tiempo, su media y su desviación. `--historial` compara ajustes entre sesiones.
- **Compara con los demás equipos** del broker (`c`) y muestra un ranking (`r`).
- **Guarda cada sesión** en `sesiones/`, fuera de git: las vueltas en `.csv` y todos los mensajes en
  `.jsonl`. Las secciones 3.4 y 7 se han sacado de ahí.
- Incluye un **simulador** de coche (`simulador.py`) para probar sin hardware con un Mosquitto local, y
  33 tests con `pytest`.

Uso rápido:

```bash
cd herramientas/telemetria
./ejecutar.sh                              # la primera vez crea el entorno e instala dependencias
./ejecutar.sh --etiqueta "0.10 0.19 189"   # etiqueta las vueltas con el ajuste
./ejecutar.sh --historial                  # compara ajustes y equipos de todas las sesiones
```

---

## 7. Resultados

Datos registrados por la herramienta de telemetría los días 15 y 17 de diciembre: **233 vueltas** de
nuestro coche, 108 de ellas completadas.

### 7.1 Evolución del ajuste

| Fecha | Ajuste (PD único) | Mejor vuelta |
|---|---|---|
| 15/12 | KP 0.11, KD 0, V 140 | 10,14 s |
| 15/12 | KP 0.105, KD 0.078, V 150 | 9,30 s |
| 15/12 | KP 0.129, KD 0.09, V 160 | 9,09 s |
| 17/12 | Tres controladores (sección 5) | 10,06 s |
| 17/12 | KP 0.10, KD 0.16–0.18, V 170 | 8,70 s |
| 17/12 | **KP 0.10, KD 0.19265, V 189–191 (final)** | **8,60 s** |

### 7.2 Ajuste final (17/12, 31 vueltas completadas)

| Métrica | Valor | Requisito |
|---|---|---|
| Mejor vuelta | **8,601 s** | ≤ 20 s |
| Media ± desviación | 8,92 ± 0,29 s | ≤ 20 s |
| Peor vuelta completada | 9,75 s | ≤ 20 s |
| Distancia de parada enviada | 4–8 cm, **30 de 31** dentro de 5–8 cm | 5–8 cm |
| Línea visible (`VISIBLE_LINE`) | 91,4 % de media | — |
| Pérdidas de línea por vuelta | ~5, todas recuperadas | — |
| Peor pérdida | 3,47 s | ≤ 5 s para la bonificación del 2 % |

Las pérdidas son salidas breves en las curvas cerradas: la búsqueda hacia el último lado visto recupera
la línea en décimas de segundo y el ESP32 publica la secuencia `LINE_LOST` → `INIT_LINE_SEARCH` →
`STOP_LINE_SEARCH` → `LINE_FOUND`. Con ese mismo ajuste hubo otras 12 vueltas no válidas: casi todas se
anularon a mano durante las pruebas, una superó los 5 s sin línea y dos se cortaron sin `END_LAP`.

En la sesión de pruebas del 17/12, la de 8,60 s fue la mejor vuelta registrada por la herramienta
entre todos los equipos, sin contar un tiempo imposible de otro equipo (1,9 s).

---

Estructura del repositorio

```
firmware_uno/     firmware del Arduino UNO (FreeRTOS)
firmware_esp/     firmware del ESP32-CAM (Wi‑Fi, MQTT, serie)
herramientas/     herramienta de telemetría (Python)
test/             sketches de prueba de cada componente (motores, IR, ultrasonidos, Wi‑Fi, MQTT, serie)
```
