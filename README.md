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
  - [1. Arduino UNO: FreeRTOS, línea, ultrasonidos y parada](#1-arduino-uno-freertos-línea-ultrasonidos-y-parada)
    - [1.1 FreeRTOS en el Arduino UNO](#11-freertos-en-el-arduino-uno)
      - [División del programa en tareas periódicas](#división-del-programa-en-tareas-periódicas)
      - [Comunicación entre tareas](#comunicación-entre-tareas)
    - [1.2 Protocolo serie entre el UNO y el ESP32](#12-protocolo-serie-entre-el-uno-y-el-esp32)
    - [1.3 Cálculo del error](#13-cálculo-del-error)
    - [1.4 Ajuste del controlador](#14-ajuste-del-controlador)
    - [1.5 Control de motores](#15-control-de-motores)
    - [1.6 Pérdida y búsqueda de línea](#16-pérdida-y-búsqueda-de-línea)
    - [1.7 LED](#17-led)
    - [1.8 Ultrasonidos](#18-ultrasonidos)
    - [1.9 Parada ante el obstáculo](#19-parada-ante-el-obstáculo)
  - [2. ESP32: Wi‑Fi, MQTT y eventos](#2-esp32-wifi-mqtt-y-eventos)
    - [2.1 Conexión](#21-conexión)
    - [2.2 Flujo de una vuelta](#22-flujo-de-una-vuelta)
    - [2.3 ¿FreeRTOS en el ESP32?](#23-freertos-en-el-esp32)
    - [2.4 Ejemplo de mensajes](#24-ejemplo-de-mensajes)
  - [3. Experimento: tres controladores PD](#3-experimento-tres-controladores-pd)
  - [4. Herramienta de telemetría (hecha con IA)](#4-herramienta-de-telemetría-hecha-con-ia)
  - [5. Resultados](#5-resultados)
    - [5.1 Evolución del ajuste](#51-evolución-del-ajuste)
    - [5.2 Ajuste final (17/12, 31 vueltas completadas)](#52-ajuste-final-1712-31-vueltas-completadas)
  - [6. Vídeos](#6-vídeos)

---

## 1. Arduino UNO: FreeRTOS, línea, ultrasonidos y parada

Código: [`firmware_uno/`](firmware_uno/).

### 1.1 FreeRTOS en el Arduino UNO

#### División del programa en tareas periódicas

Para nuestro programa hemos querido dividir el código en **tareas periódicas**, una por cada trabajo del coche, para que cada una se ejecute a su ritmo y con su prioridad. Usamos la biblioteca **Arduino_FreeRTOS** (Richard Barry). Todas esperan con `xTaskDelayUntil`, que mantiene el periodo fijo y no acumula deriva. Son tres tareas:

- **`line_task`: prioridad 3 (la más alta), pila de 192 bytes, cada ~16 ms.** El periodo es `pdMS_TO_TICKS(30)` (en clase, `30 / portTICK_PERIOD_MS`), pero como el tick del UNO es de 16 ms se queda en 1 tick. Lee los tres infrarrojos, calcula el error lateral, actualiza el LED y corrige los motores con el PD. También detecta la pérdida de línea, hace la búsqueda y cuenta las lecturas para VISIBLE_LINE. Tiene la prioridad más alta porque, si se retrasa, el coche se sale de la línea.
- **`obstacle_task`: prioridad 2, pila de 160 bytes, cada ~16 ms.** Mide con el ultrasonidos. A 13 cm o menos para el coche y sigue midiendo en cada tick (`vTaskDelay(1)`) hasta que dos medidas seguidas difieren menos de 0,4 cm, como mucho 20 ticks. Después envía OBSTACLE con esa distancia, END_LAP y VISIBLE_LINE. Medía cada 64 ms, pero en ese tiempo el coche avanzaba unos 6 cm y no paraba entre 5 y 8 cm, así que la pasamos a 1 tick.
- **`serial_task`: prioridad 1 (la más baja), pila de 160 bytes, cada ~16 ms** (mismo periodo que `line_task`). Lee las tramas que llegan del ESP32: con `{GO}` responde `{ACK}` y empieza la carrera. Además envía por el puerto serie los eventos pendientes. Es la menos prioritaria porque que un evento salga unos milisegundos más tarde no afecta a la conducción.

#### Comunicación entre tareas

- **`race_started` y `race_finished`** son `volatile bool`. `serial_task` activa la primera al recibir GO; `line_task` y `obstacle_task` activan la segunda al acabar la vuelta (obstáculo o búsqueda agotada). Mientras la carrera no ha empezado o ya ha terminado, el coche no se mueve.
- **Cola de eventos de FreeRTOS** (8 huecos). `line_task` y `obstacle_task` dejan sus eventos en la cola sin esperar (espera 0), para no frenarse si está llena, y solo `serial_task` escribe en el puerto. Así dos tareas nunca mezclan sus tramas. Al principio cada tarea escribía directamente en `Serial`: dos tareas podían mezclar sus tramas y la de línea se bloqueaba esperando a la UART.
- **Contadores de VISIBLE_LINE** (`ir_reads`, `ir_reads_visible`). Son de 16 bits y el UNO es de 8 bits, así que se leen dentro de `taskENTER_CRITICAL()` para que `line_task` no los cambie a mitad de lectura.

### 1.2 Protocolo serie entre el UNO y el ESP32

El UNO y el ESP32 se comunican por el puerto serie a **9600 baudios, 8N1**, con el interruptor S1 en la posición CAM. Para los mensajes definimos un protocolo de tramas de texto sencillo, con el mismo `protocol.h` en las dos placas. En el UNO se usa `Serial` (pines 0/1) y en el ESP32 `Serial2` (RX = GPIO33, TX = GPIO4).

- Cada trama va entre llaves: `{CÓDIGO}` o `{CÓDIGO:valor}`, con 16 caracteres como máximo. El valor es un entero sin signo en decimal.
- El receptor lee carácter a carácter: `{` empieza una trama (y descarta lo que hubiera a medias), `}` la cierra, y si pasa de 16 caracteres se descarta. Así una trama partida o rota no bloquea el receptor, que se sincroniza con la siguiente `{`. Esta lectura (`serial_link_read`) es la misma en las dos placas.
- El ESP32 descarta también las tramas con caracteres no imprimibles y comprueba el contenido: valor numérico, sin desbordamiento, `OB` mayor que 0 y `VL` de 0 a 1000. Si no es válida, la descarta y escribe `Trama serie inválida` en el monitor serie.

Del ESP32 al UNO solo va `GO`, el permiso para empezar la vuelta, que el ESP32 envía después de publicar START_LAP. Al encender, el UNO deja el coche parado y no lo mueve hasta recibir `{GO}`; entonces responde `{ACK}` y empieza la carrera, una sola vez. El ESP32 solo registra el `ACK` en el monitor serie.

Del UNO al ESP32 van los eventos, y el ESP32 publica cada uno en MQTT:

- `LL` → LINE_LOST
- `SS` → INIT_LINE_SEARCH
- `SE` → STOP_LINE_SEARCH
- `LF` → LINE_FOUND
- `OB:cm` → OBSTACLE_DETECTED, con la distancia en cm medida con el coche ya parado
- `EL` → END_LAP (el tiempo lo pone el ESP32)
- `VL:valor` → VISIBLE_LINE, en décimas de porcentaje (900 = 90,0 %)

El porcentaje viaja en décimas como entero para no enviar números con decimales por el puerto serie. El ESP32 lo divide entre 10 al construir el JSON.

### 1.3 Cálculo del error

Para calcular el error de desviación sobre la línea hemos utilizado los tres infrarrojos, usando su **valor analógico**.

Lo primero que hicimos fue hacer una lectura de estos infrarrojos (con `test/test_infrarrojo`) para poder conocer qué valores daban sobre la línea negra y sobre el suelo medio grisáceo del aula: sobre el suelo leen **0-300** y sobre la cinta **800-1000**. Con esos valores, cada lectura se normaliza a 0-1000 (300 → 0, 800 → 1000), y un sensor "ve la línea" si su valor normalizado llega a 300.

Para el error damos a cada sensor una posición (izquierdo −1000, centro 0, derecho +1000) y hacemos la **media de esas posiciones ponderada con lo que lee cada uno**. Como el centro pesa 0, queda:

`error = 1000 · (derecho − izquierdo) / (izquierdo + centro + derecho)`

Centrada da 0, a la derecha positivo y a la izquierda negativo. Por ejemplo, con 0 / 1000 / 300 sale ≈ 230: un poco a la derecha.

Cuando el centro ya no ve la línea y solo la ve un extremo, la fórmula da siempre ±1000, tanto si ese sensor tiene la línea debajo como si casi la está perdiendo por fuera. Para que el coche gire más cuanto más se escapa, sumamos lo que le falta a ese sensor para verla entera (1000 − su lectura), hasta unos ±1700. Si ningún sensor la ve, se pasa a buscar la línea.

### 1.4 Ajuste del controlador

El controlador es un **PD** (sin término integral): `corrección = KP · error + KD · (error − error anterior)`, que se suma a la rueda izquierda y se resta a la derecha sobre una velocidad base (`BASE_SPEED`).

Lo primero que hicimos fue poner una **velocidad baja** (`BASE_SPEED` 130) y únicamente un **controlador proporcional** (KP 0,12). Lo probábamos en el circuito y, mientras completase la vuelta, subíamos un poco la velocidad y con ella el proporcional. Cuando vimos que por ahí no podíamos mejorar más, añadimos el **derivativo**.

Nuestro ajuste fue **completamente empírico** y, algo importante, en cada experimento **modificábamos una sola cosa**: la velocidad, el proporcional o el derivativo. Si zigzagueaba, bajábamos el proporcional; si se nos iba de la línea, subíamos el derivativo. Así hasta acabar con:

- `BASE_SPEED` **189**
- `KP` **0,10**
- `KD` **0,19265**

### 1.5 Control de motores

En `motors.cpp`, la velocidad de cada lado (positiva hacia delante, negativa hacia atrás) se traduce al pin de dirección y a un PWM saturado entre 0 y 255 con `constrain()`.

El PD suma la corrección a la rueda izquierda y la resta a la derecha. Si la rueda exterior pasa de 255, bajamos las dos lo mismo: así se conserva la diferencia entre ruedas, que es lo que hace girar, y solo se frena un poco. Al principio recortábamos solo la exterior y en las curvas perdíamos giro. La rueda interior puede ir hacia atrás, hasta −127, para girar más cerrado.

### 1.6 Pérdida y búsqueda de línea

Cuando ningún infrarrojo ve la línea, el UNO envía una sola vez `LL` (LINE_LOST) y `SS` (INIT_LINE_SEARCH) y empieza a buscarla. Para buscarla giramos hacia el último lado donde la vimos: le pasamos al controlador un error de ±2000, más que el máximo normal, para que gire fuerte hacia ese lado.

- Si la encuentra antes de **5 s**, lo que da la wiki, envía `SE` (STOP_LINE_SEARCH) y `LF` (LINE_FOUND) y sigue con la vuelta.
- Si pasan 5 s sin encontrarla, para el coche y cierra la vuelta con `EL` (END_LAP).

### 1.7 LED

El LED RGB (con FastLED) se pone **verde** si alguno de los tres infrarrojos ve la línea y **rojo** si no la ve ninguno. Lo actualiza `line_task` en cada lectura, pero solo llamamos a `FastLED.show()` cuando cambia el color.

### 1.8 Ultrasonidos

Clase `Ultrasounds` (`Ultrasounds.h/.cpp`, pines TRIG 13 y ECHO 12):

- Pulso de 10 µs y `pulseIn` con **timeout de 5 ms**. Una lectura sin eco
  termina a tiempo y devuelve `false`, así que se marca como inválida en vez de parecer un obstáculo.
  También se descartan las lecturas por debajo de 2 cm.
- Distancia = duración × 0,0343 / 2.
- Se probó antes con regla en `test/test_ultrasonidos` (5, 8 y 15 cm, y sin eco).

### 1.9 Parada ante el obstáculo

La wiki exige parar entre 5 y 8 cm del obstáculo, con un 1 % de penalización por cada cm fuera de rango.

`obstacle_task` mide con el ultrasonidos en cada tick. Cuando detecta el obstáculo a **13 cm** o menos, corta los motores en ese momento. Con la inercia el coche todavía avanza unos cuantos cm, así que se queda a unos **6 cm**. Este umbral lo fuimos ajustando en pista.

También, la distancia que enviamos es la real con el coche ya parado, no la del momento en que lo detecta: después de parar seguimos midiendo hasta que dos medidas seguidas difieren menos de 0,4 cm (como mucho unos 320 ms) y esa es la que va en `OB`. Detrás van `EL` y `VL`. `VL` va después de `EL` para que su publicación no alargue el tiempo oficial.

---

## 2. ESP32: Wi‑Fi, MQTT y eventos

Código: [`firmware_esp/`](firmware_esp/).

### 2.1 Conexión

- **Wi‑Fi**: eduroam con WPA2-Enterprise (PEAP). Las credenciales, el ID y el nombre del equipo están en
  `firmware_esp/password.h`, que git ignora (`*password.h`). Si no se definen `MQTT_TEAM_ID` y
  `MQTT_TEAM_NAME`, la compilación falla con un mensaje claro.
- **MQTT**: Adafruit MQTT contra `193.147.79.117:21883`, topic `/SETR/2026/01/`.
- **Mantenimiento sin bloqueos** (`maintain_connection`): reintenta el Wi‑Fi cada 10 s y el MQTT cada
  0,5 s, con 1 s de timeout de conexión TCP. Si pasa un minuto sin actividad, envía un `PINGREQ` MQTT
  para que el broker no cierre la sesión mientras el coche espera.

### 2.2 Flujo de una vuelta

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

### 2.3 ¿FreeRTOS en el ESP32?

En el ESP32 no creamos tareas propias. El core Arduino del ESP32 ya ejecuta `setup()` y `loop()`
dentro de una tarea de FreeRTOS (`loopTask`). Nuestro `loop()` está escrito para no bloquearse nunca:
reintentos por tiempo, un evento por pasada y el PING activado por interrupción. FreeRTOS con prioridades
y periodos lo usamos donde importa para la nota y el control.

### 2.4 Ejemplo de mensajes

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

## 3. Experimento: tres controladores PD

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

## 4. Herramienta de telemetría (hecha con IA)

Código y manual completo: [`herramientas/telemetria/`](herramientas/telemetria/README.md).

La desarrollé con ayuda de IA (**Claude**) como herramienta de apoyo a la práctica. Es una **TUI** en
Python (`paho-mqtt` y `rich`) que se suscribe a `/SETR/2026/+/` del broker de la asignatura. **Solo
escucha y nunca publica.** La usamos en todas las sesiones de pruebas para ajustar el coche con datos
en lugar de con cronómetro.

![Captura de la herramienta de telemetría](docs/img/telemetria.png)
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
  `.jsonl`. Las secciones 2.4 y 5 se han sacado de ahí.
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

## 5. Resultados

Datos registrados por la herramienta de telemetría los días 15 y 17 de diciembre: **233 vueltas** de
nuestro coche, 108 de ellas completadas.

### 5.1 Evolución del ajuste

| Fecha | Ajuste (PD único) | Mejor vuelta |
|---|---|---|
| 15/12 | KP 0.11, KD 0, V 140 | 10,14 s |
| 15/12 | KP 0.105, KD 0.078, V 150 | 9,30 s |
| 15/12 | KP 0.129, KD 0.09, V 160 | 9,09 s |
| 17/12 | Tres controladores (sección 3) | 10,06 s |
| 17/12 | KP 0.10, KD 0.16–0.18, V 170 | 8,70 s |
| 17/12 | **KP 0.10, KD 0.19265, V 189–191 (final)** | **8,60 s** |

### 5.2 Ajuste final (17/12, 31 vueltas completadas)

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

## 6. Vídeos

Prueba en el circuito oficial (17/12/2026):

<video src="docs/videos/prueba-circuito-17dic.mp4" controls muted width="480"></video>

Si no se ve el reproductor: [abrir el vídeo](docs/videos/prueba-circuito-17dic.mp4).

---

Estructura del repositorio

```
firmware_uno/     firmware del Arduino UNO (FreeRTOS)
firmware_esp/     firmware del ESP32-CAM (Wi‑Fi, MQTT, serie)
herramientas/     herramienta de telemetría (Python)
test/             sketches de prueba de cada componente (motores, IR, ultrasonidos, Wi‑Fi, MQTT, serie)
```
