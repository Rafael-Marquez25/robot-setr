#ifndef LINE_CONTROL_H
#define LINE_CONTROL_H

#include <Arduino.h>

// Ajuste de carrera (17 dic): 3/3 vueltas limpias, 8,91 / 8,79 / 8,81 s. Mejor de la sesión: 8,69 s (KD 0.20, menos fiable)
// Ajustado desde cero: KD quita el zigzag al salir de las curvas; subir KP o KD más da vueltas completas
#define BASE_SPEED 190 //Velocidad PWM de los dos lados ucando va centrado

#define KP 0.10
#define KD 0.19267  // Subir solo cuando KP esté ajustado


// Ajustamos la velociadd cada lado con el error.
void follow_line(int error);

#endif // LINE_CONTROL_H