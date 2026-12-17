#ifndef LINE_CONTROL_H
#define LINE_CONTROL_H

#include <Arduino.h>

// Ajuste de nuestras mejores vueltas: 9,09 y 9,11 s (15 dic)
#define BASE_SPEED 160 //Velocidad PWM de los dos lados ucando va centrado

#define KP 0.129
#define KD 0.09  // Subir solo cuando KP esté ajustado

// Ajustamos la velociadd cada lado con el error.
void follow_line(int error);

#endif // LINE_CONTROL_H