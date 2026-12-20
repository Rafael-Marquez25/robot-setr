# coche-setr

## FreeRTOS en el Arduino UNO

*Autor: David (estructura y tareas). La cola de eventos y los contadores de VISIBLE_LINE son de Rafa.*

El firmware del UNO (`firmware_uno/firmware_uno.ino`) usa la librería **Arduino FreeRTOS** (Richard Barry). En `setup()` se inicializan los motores, el puerto serie, el LED y el ultrasonidos, y se crean las tareas; `loop()` se queda vacío porque todo el trabajo lo hacen ellas.

### División del programa en tareas periódicas

Para nuestro programa hemos querido dividir el código en **tareas periódicas**, una por cada trabajo del coche, para que cada una se ejecute a su ritmo y con su prioridad. Todas esperan con `xTaskDelayUntil`, que mantiene el periodo fijo. Son tres tareas:

- **`line_task`: prioridad 3 (la más alta), pila de 192 bytes, cada ~16 ms.** El periodo es `pdMS_TO_TICKS(30)` (en clase, `30 / portTICK_PERIOD_MS`), pero como el tick del UNO es de 16 ms se queda en 1 tick. Lee los tres infrarrojos, calcula el error lateral, actualiza el LED y corrige los motores con el PD. También detecta la pérdida de línea, hace la búsqueda y cuenta las lecturas para VISIBLE_LINE. Tiene la prioridad más alta porque, si se retrasa, el coche se sale de la línea.
- **`obstacle_task`: prioridad 2, pila de 160 bytes, cada ~16 ms.** Mide con el ultrasonidos. A 13 cm o menos para el coche y sigue midiendo en cada tick (`vTaskDelay(1)`) hasta que dos medidas seguidas difieren menos de 0,4 cm, como mucho 20 ticks. Después envía OBSTACLE con esa distancia, END_LAP y VISIBLE_LINE. Medía cada 64 ms, pero en ese tiempo el coche avanzaba unos 6 cm y no paraba entre 5 y 8 cm, así que la pasamos a 1 tick.
- **`serial_task`: prioridad 1 (la más baja), pila de 160 bytes, cada ~16 ms** (mismo periodo que `line_task`). Lee las tramas que llegan del ESP32: con `{GO}` responde `{ACK}` y empieza la carrera. Además envía por el puerto serie los eventos pendientes. Es la menos prioritaria porque que un evento salga unos milisegundos más tarde no afecta a la conducción.

### Comunicación entre tareas

- **`race_started` y `race_finished`** son `volatile bool`. `serial_task` activa la primera al recibir GO; `line_task` y `obstacle_task` activan la segunda al acabar la vuelta (obstáculo o búsqueda agotada). Mientras la carrera no ha empezado o ya ha terminado, el coche no se mueve.
- **Cola de eventos de FreeRTOS** (8 huecos). `line_task` y `obstacle_task` dejan sus eventos en la cola sin esperar (espera 0), para no frenarse si está llena, y solo `serial_task` escribe en el puerto. Así dos tareas nunca mezclan sus tramas.
- **Contadores de VISIBLE_LINE** (`ir_reads`, `ir_reads_visible`). Son de 16 bits y el UNO es de 8 bits, así que se leen dentro de `taskENTER_CRITICAL()` para que `line_task` no los cambie a mitad de lectura.

## Protocolo serie entre el UNO y el ESP32

El UNO y el ESP32 se comunican por el puerto serie a **9600 baudios, 8N1**, con el interruptor S1 en la posición CAM. Para los mensajes definimos un protocolo de tramas de texto sencillo, con el mismo `protocol.h` en las dos placas:

- Cada trama va entre llaves: `{CÓDIGO}` o `{CÓDIGO:valor}`, con 16 caracteres como máximo.
- El receptor lee carácter a carácter: `{` empieza una trama (y descarta lo que hubiera a medias), `}` la cierra, y si pasa de 16 caracteres se descarta. Así una trama partida o rota no bloquea el receptor.

Del ESP32 al UNO solo va `GO`, el permiso para empezar la vuelta, que el ESP32 envía después de publicar START_LAP. Al encender, el UNO deja el coche parado y no lo mueve hasta recibir `{GO}`; entonces responde `{ACK}` y empieza la carrera, una sola vez.

Del UNO al ESP32 van los eventos, y el ESP32 publica cada uno en MQTT:

- `LL` → LINE_LOST
- `SS` → INIT_LINE_SEARCH
- `SE` → STOP_LINE_SEARCH
- `LF` → LINE_FOUND
- `OB:cm` → OBSTACLE_DETECTED, con la distancia
- `EL` → END_LAP (el tiempo lo pone el ESP32)
- `VL:valor` → VISIBLE_LINE, en décimas de porcentaje (900 = 90,0 %)

## Cálculo del error

Para calcular el error de desviación sobre la línea hemos utilizado los tres infrarrojos, usando su **valor analógico**.

Lo primero que hicimos fue hacer una lectura de estos infrarrojos (con `test/test_infrarrojo`) para poder conocer qué valores daban sobre la línea negra y sobre el suelo medio grisáceo del aula: sobre el suelo leen **0-300** y sobre la cinta **800-1000**. Con esos valores, cada lectura se normaliza a 0-1000 (300 → 0, 800 → 1000), y un sensor "ve la línea" si su valor normalizado llega a 300.

Para el error damos a cada sensor una posición (izquierdo −1000, centro 0, derecho +1000) y hacemos la **media de esas posiciones ponderada con lo que lee cada uno**. Como el centro pesa 0, queda:

`error = 1000 · (derecho − izquierdo) / (izquierdo + centro + derecho)`

Centrada da 0, a la derecha positivo y a la izquierda negativo. Por ejemplo, con 0 / 1000 / 300 sale ≈ 230: un poco a la derecha.

Cuando el centro ya no ve la línea y solo la ve un extremo, la fórmula da siempre ±1000, tanto si ese sensor tiene la línea debajo como si casi la está perdiendo por fuera. Para que el coche gire más cuanto más se escapa, sumamos lo que le falta a ese sensor para verla entera (1000 − su lectura), hasta unos ±1700. Si ningún sensor la ve, se pasa a buscar la línea.

## Ajuste del controlador

El controlador es un **PD** (sin término integral): `corrección = KP · error + KD · (error − error anterior)`, que se suma a la rueda izquierda y se resta a la derecha sobre una velocidad base (`BASE_SPEED`).

Lo primero que hicimos fue poner una **velocidad baja** (`BASE_SPEED` 130) y únicamente un **controlador proporcional** (KP 0,12). Lo probábamos en el circuito y, mientras completase la vuelta, subíamos un poco la velocidad y con ella el proporcional. Cuando vimos que por ahí no podíamos mejorar más, añadimos el **derivativo**.

Nuestro ajuste fue **completamente empírico** y, algo importante, en cada experimento **modificábamos una sola cosa**: la velocidad, el proporcional o el derivativo. Si zigzagueaba, bajábamos el proporcional; si se nos iba de la línea, subíamos el derivativo. Así hasta acabar con:

- `BASE_SPEED` **189**
- `KP` **0,10**
- `KD` **0,19265**

## Control de motores

Cada lado del coche recibe una velocidad con signo: positiva hacia delante, negativa hacia atrás y 0 parado. En `motors.cpp` se traduce al pin de dirección y a un PWM saturado entre 0 y 255. Al arrancar, primero dejamos los motores parados y después activamos el STBY del driver, para que el coche no se mueva solo al encenderlo.

El PD suma la corrección a la rueda izquierda y la resta a la derecha. Si la rueda exterior pasa de 255, bajamos las dos lo mismo: así se conserva la diferencia entre ruedas, que es lo que hace girar, y solo se frena un poco. Al principio recortábamos solo la exterior y en las curvas perdíamos giro. La rueda interior puede ir hacia atrás, hasta −127, para girar más cerrado.

## Pérdida y búsqueda de línea

Cuando ningún infrarrojo ve la línea, el UNO envía una sola vez `LL` (LINE_LOST) y `SS` (INIT_LINE_SEARCH) y empieza a buscarla. Para buscarla giramos hacia el último lado donde la vimos: le pasamos al controlador un error de ±2000, más que el máximo normal, para que gire fuerte hacia ese lado. Ese lado solo lo apuntamos cuando el error pasa de 200, porque por debajo es ruido de ir centrados y podría cambiarlo.

- Si la encuentra antes de **5 s**, lo que da la wiki, envía `SE` (STOP_LINE_SEARCH) y `LF` (LINE_FOUND) y sigue con la vuelta.
- Si pasan 5 s sin encontrarla, para el coche y cierra la vuelta con `EL` (END_LAP).

## LED

El LED RGB (con FastLED) se pone **verde** si alguno de los tres infrarrojos ve la línea y **rojo** si no la ve ninguno. Lo actualiza `line_task` en cada lectura, pero solo llamamos a `FastLED.show()` cuando cambia el color.

## Parada ante el obstáculo

`obstacle_task` mide con el ultrasonidos en cada tick. Cuando detecta el obstáculo a **13 cm** o menos, corta los motores en ese momento. Con la inercia el coche todavía avanza unos 7 cm, así que se queda a unos **6 cm**, dentro de los 5-8 cm que pide la wiki. Ese umbral lo fuimos ajustando en pista.

Además, la distancia que enviamos es la real con el coche ya parado, no la del momento en que lo detecta: después de parar seguimos midiendo hasta que dos medidas seguidas difieren menos de 0,4 cm (como mucho unos 320 ms) y esa es la que va en `OB`. Detrás van `EL` y `VL`; VISIBLE_LINE va después de END_LAP para no alargar el tiempo oficial.

## Resultados en pista

Los tiempos los registramos con nuestra herramienta de telemetría (`herramientas/telemetria`), que escucha el MQTT y guarda cada vuelta con su ajuste.

- **15 dic:** con los ajustes agresivos del principio (KP 0,15-0,19, KD 0,22-0,3, velocidad 155-190) no completábamos ninguna vuelta. La primera completa llegó bajando a solo proporcional y velocidad 140: **12,23 s**. Al añadir el derivativo las pérdidas de línea bajaron de 4 a 1 por vuelta (**9,81 s**) y, subiendo poco a poco, acabamos el día con **9,09 y 9,11 s** (velocidad 160, KP 0,129, KD 0,09).
- **17 dic, mañana:** probamos tres controladores (recta, curva suave y curva cerrada), pero eran más lentos y perdían más la línea (10-11 s con 8-12 pérdidas) que el PD único (9,1 s con 1-2 pérdidas), así que volvimos al PD.
- **17 dic, circuito oficial:** con velocidad 180, KP 0,10 y KD 0,19 hicimos **3 vueltas limpias de 3: 8,91, 8,79 y 8,81 s**. Con KD 0,20 llegamos a 8,69 s, pero era menos fiable.

## Vídeos

Prueba en el circuito oficial (17/12/2026):

<video src="docs/videos/prueba-circuito-17dic.mp4" controls muted width="480"></video>

Si no se ve el reproductor: [abrir el vídeo](docs/videos/prueba-circuito-17dic.mp4).
