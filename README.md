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

## Cálculo del error

Para calcular el error de desviación sobre la línea hemos utilizado los tres infrarrojos, usando su **valor analógico**.

Lo primero que hicimos fue hacer una lectura de estos infrarrojos (con `test/test_infrarrojo`) para poder conocer qué valores daban sobre la línea negra y sobre el suelo medio grisáceo del aula: sobre el suelo leen **0-300** y sobre la cinta **800-1000**. Con esos valores, cada lectura se normaliza a 0-1000 (300 → 0, 800 → 1000), y un sensor "ve la línea" si su valor normalizado llega a 300.

Para el error damos a cada sensor una posición (izquierdo −1000, centro 0, derecho +1000) y hacemos la **media de esas posiciones ponderada con lo que lee cada uno**. Como el centro pesa 0, queda:

`error = 1000 · (derecho − izquierdo) / (izquierdo + centro + derecho)`

Centrada da 0, a la derecha positivo y a la izquierda negativo. Por ejemplo, con 0 / 1000 / 300 sale ≈ 230: un poco a la derecha.

Cuando el centro ya no ve la línea y solo la ve un extremo, la fórmula da siempre ±1000, tanto si ese sensor tiene la línea debajo como si casi la está perdiendo por fuera. Para que el coche gire más cuanto más se escapa, sumamos lo que le falta a ese sensor para verla entera (1000 − su lectura), hasta unos ±1700. Si ningún sensor la ve, se pasa a buscar la línea.

## Ajuste del controlador

El controlador es un **PD** (sin término integral): `corrección = KP · error + KD · (error − error anterior)`, que se suma a la rueda izquierda y se resta a la derecha sobre una velocidad base. Lo fuimos ajustando así:

1. **Primera versión (14 dic):** solo proporcional, KP 0,1, a velocidad máxima (255).
2. **Primero KP, a poca velocidad (15 dic):** bajamos a 130 y ajustamos KP con KD a 0. Un ajuste más agresivo (velocidad 185, KP 0,24, KD 0,45) no funcionó. Subiendo poco a poco llegamos a velocidad 160, KP 0,129 y KD 0,09, nuestro primer ajuste fiable: 9,09 y 9,11 s.
3. **Varios controladores (17 dic, mañana):** probamos a cambiar de KP, KD y velocidad según el error (recta, curva suave y curva cerrada) y llegamos a 8,88 s, pero volvimos al PD único con el ajuste fiable.
4. **Mejoras y ajuste de carrera (17 dic, tarde):** mejoramos el error cuando la línea se escapa por un extremo y, si una rueda pasa de 255, ahora bajamos las dos lo mismo para no perder giro en las curvas. Con eso ajustamos de nuevo desde cero: KD quita el zigzag al salir de las curvas. Con velocidad 180, KP 0,10 y KD 0,19 hicimos 3 vueltas limpias de 3 (8,91 / 8,79 / 8,81 s). Con KD 0,20 sacamos 8,69 s, pero era menos fiable.
5. **Valores finales:** velocidad 189, KP 0,10 y KD 0,19265.

## Vídeos

Prueba en el circuito oficial (17/12/2026):

<video src="docs/videos/prueba-circuito-17dic.mp4" controls muted width="480"></video>

Si no se ve el reproductor: [abrir el vídeo](docs/videos/prueba-circuito-17dic.mp4).
