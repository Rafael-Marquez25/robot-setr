#ifndef IR_SENSOR_H
#define IR_SENSOR_H

#include <Arduino.h>
// Pines sens Infrarrojos
#define PIN_ITR20001_LEFT A2
#define PIN_ITR20001_MIDDLE A1
#define PIN_ITR20001_RIGHT A0

// Medidas de los Infrarrojos:
#define IR_MIN 300
#define IR_MAX 800 // Encima de la linea obteníamos entre 800 y 1000 y pico
#define IR_SCALE 1000

// A partir de 300, vemos "algo" la línea
#define LINE_TRESHOLD 300

struct ir_values {
  int left;
  int middle;
  int right;
};

// Lectura 3 sensores y noralizamos a 1000
void read_ir(struct ir_values *values);

// Error con el que se busca la línea al perderla: más que el máximo que da compute_line_error (~1700)
#define IR_ERROR_MAX (2 * IR_SCALE)

// Solo apuntamos el lado de la línea si el error pasa de esto: por debajo es ruido de ir centrados
#define SIDE_MIN_ERROR 200

// Calculamos el error de desviación:
bool compute_line_error(const struct ir_values *values, int *error);

#endif //IR_SENSOR_H