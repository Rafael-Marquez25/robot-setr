#ifndef LINE_CONTROL_H
#define LINE_CONTROL_H

#include <Arduino.h>

#define BASE_SPEED 160 //Velocidad PWM de los dos lados ucando va centrado

#define KP 0.129
#define KD 0.09  // Subir solo cuando KP esté ajustado

// Ajustamos la velociadd cada lado con el error.
void follow_line(int error);

// Giro de búsqueda cuando no se ve la línea. No depende de KP, KD ni BASE_SPEED
#define SEARCH_OUTER_SPEED 180
#define SEARCH_INNER_SPEED -80 // Negativo: la rueda interior va marcha atrás

// Gira hacia el lado donde se vio la línea por última vez.
void search_line(bool to_right);

#endif // LINE_CONTROL_H