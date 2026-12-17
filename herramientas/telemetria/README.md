# Telemetría del coche

Herramienta de terminal para las pruebas de la práctica 4 de SETR (sigue líneas). Se suscribe al
topic MQTT de todos los equipos, muestra en vivo los tiempos de vuelta y otras estadísticas de
nuestro coche y las compara con las del resto. Es independiente del firmware y solo escucha: nunca
publica nada.

Desarrollada con ayuda de IA (Claude) como herramienta de apoyo.

## Uso

Necesita Linux y Python 3.10 o posterior con `venv`.

```bash
./ejecutar.sh                                  # la primera vez instala las dependencias
./ejecutar.sh --etiqueta "0.24 0.45 185"       # empieza con un ajuste ya anotado
./ejecutar.sh --sesion                         # lista las sesiones guardadas
./ejecutar.sh --sesion 20261215-142105         # sigue con una en concreto
./ejecutar.sh --nueva pista-b                  # empieza otra (el nombre es opcional)
./ejecutar.sh --historial                      # compara ajustes y equipos con todas las sesiones
```

Sin opciones sigue con la última sesión usada: recupera sus vueltas, continúa la numeración y permite anular
o anotar las anteriores. Una sesión solo puede estar abierta en una ventana. La vuelta que esté en curso
al salir no se guarda.

El coche envía solo el ajuste de sus tres controladores al empezar cada vuelta
(`/SETR/2026/01/ajuste`), y la vuelta queda anotada sin tocar nada. Salen de
`firmware_uno/line_control.h`. El UNO y la ESP deben llevar la misma versión del firmware.
Mandan sobre lo fijado con `e` o `--etiqueta`; `p` permite corregirlo después. Un texto libre, como
`ruedas limpias`, hay que anotarlo con `p` al terminar.

Escucha `/SETR/2026/+/` en `193.147.79.117:21883` (`--host` y `--puerto`). Nuestro equipo es el
`01` (`--equipo`).

| Tecla | Acción |
|---|---|
| `c` | Cambia entre nuestro coche y la comparativa de equipos |
| `r` | Ranking con la última vuelta de cada equipo y la mejor nuestra. Otra vez, vuelve a la comparativa |
| `p` | Anota el PID y la velocidad de nuestra última vuelta terminada. Vacío repite el último anotado |
| `e` | Fija el PID y la velocidad de las vueltas que empiecen después. Vacío lo quita |
| `n` | Anula la vuelta terminada cuyo número escribas (`5`), o la vuelve a validar. Vacío es la última |
| `n` en la comparativa | Anula la mejor vuelta del equipo cuyo ID escribas (`6`) y pasa a contar la siguiente mejor. Vacío es el primero de la clasificación. Con el número de vuelta (`6 5`) anula esa o la recupera |
| `q` | Sale |

El ajuste se escribe con los números separados por espacios. La velocidad es el `BASE_SPEED` del UNO:

| Se escribe | Se guarda |
|---|---|
| `0.24 0.45 185` | `KP=0.24 KD=0.45 V=185` |
| `0.24 0.45` | `KP=0.24 KD=0.45` |
| `0.24 0 0.45 185` | `KP=0.24 KI=0 KD=0.45 V=185` |
| `v=185 kp=0.24` | `KP=0.24 V=185` |

Cualquier otro texto se guarda tal cual. Las vueltas con el mismo ajuste se agrupan.

El ajuste que envía el coche se guarda como
`R=0.133/0.1/170 S=0.115/0.12/160 C=0.14/0.1/150 M=300/600/400/50/150/100`:

| Parte | Valores de `line_control.h` |
|---|---|
| `R` | Recta: `KP`, `KD` y `BASE_SPEED` |
| `S` | Curva suave: `SOFT_KP`, `SOFT_KD` y `SOFT_SPEED` |
| `C` | Curva cerrada: `TIGHT_KP`, `TIGHT_KD` y `TIGHT_SPEED` |
| `M` | Cambio de modo: `SOFT_ENTER_ERROR`, `TIGHT_ENTER_ERROR`, `TIGHT_EXIT_ERROR`, `TIGHT_EXIT_MS`, `STRAIGHT_ENTER_ERROR` y `STRAIGHT_CONFIRM_MS` |

El panel **Controladores** muestra los de la última vuelta que los tenga. `Entra` es el error con el que
se pasa a ese modo: `<150/100ms` es por debajo de 150 durante 100 ms, y en la suave `>300` es viniendo
de recta y `<400/50ms` viniendo de cerrada. En las tablas, `actual` es ese mismo ajuste y en los demás
solo aparece lo que cambia. Si el panel no cabe, se escriben enteros. `--historial` también los escribe
enteros. Se siguen aceptando el firmware y las sesiones con un solo KP, KD y velocidad.

A partir de 100 columnas muestra también los requisitos de la wiki, la comparativa por ajuste y los
eventos.

## Cómo se interpretan los datos

- **Tiempo**: el oficial, `END_LAP.time`. El cronómetro en vivo es orientativo por la latencia.
- **Completada**: ha llegado `END_LAP`. Solo estas cuentan para mejor, media y desviación.
- **Nula**: más de 5 s entre `LINE_LOST` y `LINE_FOUND` (o `STOP_LINE_SEARCH`), o anulada con `n`.
  Si el coche se sale del circuito sin saberlo, hay que anularla a mano. Las de otros equipos con
  tiempos imposibles, también: con `n` en la comparativa. Queda guardado en la sesión.
- **Interrumpida**: empieza otra vuelta sin `END_LAP`, o pasan 15 s sin mensajes.
- **Asterisco**: datos parciales, porque la herramienta arrancó a mitad de vuelta o perdió la
  conexión.
- **Sin línea**: aproximado, se mide con la hora de llegada de los mensajes.
- **Equipos**: se ordenan por su mejor vuelta de la sesión. `Dif.` es respecto
  a la nuestra y `Pérd./v` son las pérdidas de línea por vuelta.
- **Ranking (`r`)**: cada equipo cuenta con su última vuelta completada de la sesión y el nuestro con
  la mejor, así que no es una comparación en igualdad. La columna `Vuelta` dice cuál se usa.
- **Mensajes incorrectos**: se cuentan (`Incorr.`) pero no se usan. Un equipo que envíe mal el JSON
  puede salir sin tiempos aunque dé vueltas.
- **Distancia**: la que envía el coche, que puede no coincidir con la distancia final tras frenar.

Cada sesión se guarda en `sesiones/`, fuera de git: las vueltas en `.csv` y todos los mensajes
recibidos en `.jsonl`.

## Probar sin coche

Con un Mosquitto local en el puerto 1883:

```bash
./ejecutar.sh --host localhost --puerto 1883   # terminal 1
.venv/bin/python -E simulador.py               # terminal 2
.venv/bin/python -E simulador.py --equipo 02   # terminal 3, un rival
```

Con un `--host` distinto del de la asignatura se empieza siempre una sesión nueva, salvo que se indique
`--sesion`. Las vueltas simuladas también se guardan. Borra sus archivos de `sesiones/` para que no aparezcan en
`--historial`.

## Código

| Archivo | Contenido |
|---|---|
| `protocolo.py` | Validación del JSON según la wiki |
| `vueltas.py` | Reconstrucción de vueltas, estadísticas y requisitos |
| `interfaz.py` | Pantalla |
| `sesion.py` | Guardado e historial |
| `telemetria.py` | Programa principal: MQTT, teclado y bucle |
| `simulador.py` | Coche simulado |

Tests:

```bash
.venv/bin/pip install pytest
.venv/bin/python -E -m pytest
```

`-E` evita que el entorno de ROS, si está cargado, interfiera.
