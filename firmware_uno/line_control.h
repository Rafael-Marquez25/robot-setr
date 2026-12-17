#ifndef LINE_CONTROL_H
#define LINE_CONTROL_H

#include <Arduino.h>

// Los valores de los tres modos y del cambio de modo se envían a la telemetría (send_tuning)

// MODO RECTA: ajuste de nuestra mejor vuelta (8,88 s)
#define BASE_SPEED 170 //Velocidad PWM de los dos lados ucando va centrado
#define KP 0.133
#define KD 0.1  // Subir solo cuando KP esté ajustado

// MODO CURVA SUAVE: corrige menos y amortigua más, para no zigzaguear
#define SOFT_SPEED 160
#define SOFT_KP 0.115
#define SOFT_KD 0.12

// MODO CURVA CERRADA: más lento y con más giro
#define TIGHT_SPEED 150
#define TIGHT_KP 0.14
#define TIGHT_KD 0.1

// Cambio de modo. Se entra en curva al instante y se sale al confirmar durante un tiempo
#define SOFT_ENTER_ERROR 300     // Por encima, de recta a suave
#define TIGHT_ENTER_ERROR 600    // Por encima, a cerrada: la línea está casi en el extremo
#define TIGHT_EXIT_ERROR 400     // Por debajo durante TIGHT_EXIT_MS, de cerrada a suave
#define TIGHT_EXIT_MS 50
#define STRAIGHT_ENTER_ERROR 150 // Por debajo durante STRAIGHT_CONFIRM_MS, de suave a recta
#define STRAIGHT_CONFIRM_MS 100

// Ajustamos la velociadd cada lado con el error.
void follow_line(int error);

// Giro de búsqueda cuando no se ve la línea. No depende de KP, KD ni BASE_SPEED
#define SEARCH_OUTER_SPEED 180
#define SEARCH_INNER_SPEED -80 // Negativo: la rueda interior va marcha atrás

// Gira hacia el lado donde se vio la línea por última vez.
void search_line(bool to_right);

#endif // LINE_CONTROL_H