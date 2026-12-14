#ifndef LINE_CONTROL_H
#define LINE_CONTROL_H

#include <Arduino.h>

#define BASE_SPEED 255 //Velocidad PWM de los dos lados ucando va centrado

#define KP 0.1
#define KD 0      //0.044?

// Ajustamos la velociadd cada lado con el error.
void follow_line(int error);

#endif // LINE_CONTROL_H