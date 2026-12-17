#!/usr/bin/env python3
"""Imita los mensajes del coche para probar la telemetría con un Mosquitto local."""

import argparse
import json
import random
import sys
import time

import paho.mqtt.client as mqtt

SERVIDOR_REAL = "193.147.79.117"
AJUSTE = {"recta": [0.133, 0.1, 170], "suave": [0.115, 0.12, 160], "cerrada": [0.14, 0.1, 150],
          "cambio": [300, 600, 400, 50, 150, 100]}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--equipo", default="01")
    p.add_argument("--host", default="localhost")
    p.add_argument("--puerto", type=int, default=1883)
    p.add_argument("--vueltas", type=int, default=5)
    p.add_argument("--duracion", type=float, default=10.0, help="segundos por vuelta, aprox.")
    args = p.parse_args()
    if args.host == SERVIDOR_REAL:
        p.error("no simules en el servidor de la asignatura: contamina vuestros datos")

    cliente = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    try:
        cliente.connect(args.host, args.puerto)
    except OSError as error:
        print(f"No hay broker en {args.host}:{args.puerto} ({error}).", file=sys.stderr)
        return 1
    cliente.loop_start()

    def publicar(accion: str, **campos) -> None:
        datos = {"team_name": "Simulador", "id": args.equipo, "action": accion, **campos}
        cliente.publish(f"/SETR/2026/{args.equipo}/", json.dumps(datos), qos=1).wait_for_publish(5)
        print(accion, campos or "")

    for numero in range(1, args.vueltas + 1):
        # Cada tercera vuelta se pierde del todo, como cuando el UNO agota la búsqueda:
        # no hay END_LAP y los PING continúan.
        abandona = numero % 3 == 0
        duracion = args.duracion * random.uniform(0.9, 1.1)
        eventos = [(s, "PING", {"time": int(s * 1000)}) for s in range(0, int(duracion) + 1, 4)]
        if abandona:
            eventos = [(s, "PING", {"time": s * 1000}) for s in range(0, 13, 4)]
            eventos += [(2, "LINE_LOST", {}), (2, "INIT_LINE_SEARCH", {})]
        else:
            if numero % 2 == 0:
                eventos += [(duracion / 2, "LINE_LOST", {}),
                            (duracion / 2, "INIT_LINE_SEARCH", {}),
                            (duracion / 2 + 0.8, "LINE_FOUND", {})]
            eventos += [(duracion, "OBSTACLE_DETECTED", {"distance": random.randint(5, 10)}),
                        (duracion, "END_LAP", {"time": int(duracion * 1000)})]
        publicar("START_LAP")
        cliente.publish(f"/SETR/2026/{args.equipo}/ajuste",
                        json.dumps(AJUSTE), qos=1)
        inicio = time.monotonic()
        for instante, accion, campos in sorted(eventos, key=lambda e: e[0]):
            time.sleep(max(0, inicio + instante - time.monotonic()))
            publicar(accion, **campos)
        time.sleep(2)

    cliente.disconnect()
    cliente.loop_stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
