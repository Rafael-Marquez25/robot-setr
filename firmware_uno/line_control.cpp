#include "line_control.h"
#include "motors.h"
#include "ir_sensor.h"

static int last_error = 0;

void follow_line(int error) {
  float correction = KP*error + KD*(error - last_error);
  int left = BASE_SPEED + (int)correction;
  int right = BASE_SPEED - (int)correction;

  left = constrain(left,-MAX_PWM/2,MAX_PWM); //Limitamos de 0 a 255.
  right = constrain(right,-MAX_PWM/2,MAX_PWM);

  set_left_motor(left);
  set_right_motor(right);
  last_error = error;
}

void search_line(bool to_right) {
  set_left_motor(to_right ? SEARCH_OUTER_SPEED : SEARCH_INNER_SPEED);
  set_right_motor(to_right ? SEARCH_INNER_SPEED : SEARCH_OUTER_SPEED);
  // La línea reaparece por el extremo: evita un salto del término KD al recuperarla
  last_error = to_right ? IR_SCALE : -IR_SCALE;
}
