#ifndef LINE_CONTROL_H
#define LINE_CONTROL_H

#include <Arduino.h>

// MODO RECTA: ajuste de nuestra mejor vuelta (8,88 s). Es el que se envía a la telemetría
#define BASE_SPEED 170 //Velocidad PWM de los dos lados ucando va centrado
#define KP 0.133
#define KD 0.1  // Subir solo cuando KP esté ajustado

// MODO CURVA: más lento y con más giro
#define CURVE_SPEED 150
#define CURVE_KP 0.14
#define CURVE_KD 0.1

// Cambio de modo. Entre los dos umbrales se mantiene el modo que hubiera
#define CURVE_ENTER_ERROR 300    // Por encima, pasa a curva al instante
#define STRAIGHT_ENTER_ERROR 150 // Por debajo durante STRAIGHT_CONFIRM_MS, pasa a recta
#define STRAIGHT_CONFIRM_MS 100

// Ajustamos la velociadd cada lado con el error.
void follow_line(int error);

// Giro de búsqueda cuando no se ve la línea. No depende de KP, KD ni BASE_SPEED
#define SEARCH_OUTER_SPEED 180
#define SEARCH_INNER_SPEED -80 // Negativo: la rueda interior va marcha atrás

// Gira hacia el lado donde se vio la línea por última vez.
void search_line(bool to_right);

#endif // LINE_CONTROL_H