#include "ir_sensor.h"

// Normalizamos:
static int normalize_ir(int raw) {
  long value = (long)(raw - IR_MIN) * IR_SCALE / (IR_MAX - IR_MIN);

  return constrain(value, 0, IR_SCALE);
}

static bool sees_line(int value) {
  // Si el valor está por encima de nuestro mínimo, devuelve true y sí ve la línea
  return value >= LINE_TRESHOLD;
}

void read_ir(struct ir_values *values) {
  values->left = normalize_ir(analogRead(PIN_ITR20001_LEFT));
  values->middle = normalize_ir(analogRead(PIN_ITR20001_MIDDLE));
  values->right = normalize_ir(analogRead(PIN_ITR20001_RIGHT));
}

bool compute_line_error(const struct ir_values *values, int *error) {
  // SUma de las 3 lecturas:
  long sum = (long)values->left + values->middle + values->right;
  // centro pesa 0
  long weighted = (long)(values->right - values->left) * IR_SCALE;

  if (!sees_line(values->left) && !sees_line(values->middle) &&
      !sees_line(values->right)) {
      return false;
  }
  // El error va de -1000 (FULL IZQUIERDA), hasta +1000(FULL DERECHA)
  // Pasando por -300 (un poco izq), 0 CENTRADO, +300 (un poco der)
  *error = weighted / sum;

  // Si el centro ya no la ve y solo la ve un extremo, la fórmula se queda en +-1000 aunque la línea
  // se siga escapando. Sumamos lo que le falta al extremo para verla entera: cuanto menos la ve, más
  // error (hasta unos +-1700, con el extremo en el umbral). Se pondera con lo poco que aún ve el centro
  // para que no haya salto al pasar el centro por el umbral.
  bool left_sees = sees_line(values->left);
  bool right_sees = sees_line(values->right);
  if (!sees_line(values->middle) && left_sees != right_sees) {
    int outer = right_sees ? values->right : values->left;
    long extra = (long)(IR_SCALE - outer) * (LINE_TRESHOLD - values->middle) / LINE_TRESHOLD;
    *error += right_sees ? extra : -extra;
  }
  return true;
}