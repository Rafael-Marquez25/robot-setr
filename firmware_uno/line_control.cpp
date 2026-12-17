#include "line_control.h"
#include "motors.h"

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