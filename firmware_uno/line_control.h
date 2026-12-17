#ifndef LINE_CONTROL_H
#define LINE_CONTROL_H

#include <Arduino.h>

// Ajuste de carrera (17 dic): 3/3 vueltas limpias, 8,91 / 8,79 / 8,81 s. Mejor de la sesión: 8,69 s (KD 0.20, menos fiable)
// Ajustado desde cero: KD quita el zigzag al salir de las curvas; subir KP o KD más da vueltas completas
#define BASE_SPEED 180 //Velocidad PWM de los dos lados ucando va centrado

#define KP 0.10
#define KD 0.19  // Subir solo cuando KP esté ajustado

// Velocidad según el error: BASE_SPEED es la de ir centrado y se le resta SPEED_DROP por cada
// 1000 de error, de forma continua (con error 1000, BASE_SPEED - SPEED_DROP). 0 = velocidad fija
#define SPEED_DROP 0

// Ajustamos la velociadd cada lado con el error.
void follow_line(int error);

#endif // LINE_CONTROL_H