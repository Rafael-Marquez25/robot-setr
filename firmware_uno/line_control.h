#ifndef LINE_CONTROL_H
#define LINE_CONTROL_H

#include <Arduino.h>

#define BASE_SPEED 185 //Velocidad PWM de los dos lados ucando va centrado

#define KP 0.240
#define KD 0.45  // Subir solo cuando KP esté ajustado

// Ajustamos la velociadd cada lado con el error.
void follow_line(int error);

#endif // LINE_CONTROL_H