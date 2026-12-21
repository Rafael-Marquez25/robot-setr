#include "line_control.h"
#include "motors.h"

static int last_error = 0;

void follow_line(int error) {
  float correction = KP*error + KD*(error - last_error);
  int giro = (int)correction;
  int base = BASE_SPEED - min(30, abs(giro) / 3);

  int left = base + giro;
  int right = base - giro;

  // Si la rueda exterior pasa de MAX_PWM, bajamos las dos lo mismo: se conserva la diferencia
  // entre ruedas (el giro) y se frena un poco. Recortar solo la exterior quitaba giro en las curvas
  int over = max(left, right) - MAX_PWM;
  if (over > 0) {
    left -= over;
    right -= over;
  }

  left = constrain(left,-MAX_PWM/2,MAX_PWM); //Limitamos de -127 a 255
  right = constrain(right,-MAX_PWM/2,MAX_PWM);

  set_left_motor(left);
  set_right_motor(right);
  last_error = error;
}