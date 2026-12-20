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

## Vídeos

Prueba en el circuito oficial (17/12/2026):

<video src="docs/videos/prueba-circuito-17dic.mp4" controls muted width="480"></video>

Si no se ve el reproductor: [abrir el vídeo](docs/videos/prueba-circuito-17dic.mp4).
