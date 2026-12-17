#include "line_control.h"
#include "motors.h"
#include "ir_sensor.h"

static int last_error = 0;
static bool in_curve = true; // Empezamos en el modo lento hasta confirmar recta
static unsigned long last_off_center_ms = 0; // Última vez que no íbamos centrados

// Elige recta o curva según el error, sin saltar de uno a otro continuamente
static void update_mode(int error) {
  unsigned long now = millis();
  int deviation = abs(error);

  if (deviation >= STRAIGHT_ENTER_ERROR) {
    last_off_center_ms = now;
  }
  if (deviation > CURVE_ENTER_ERROR) {
    in_curve = true;
  } else if (now - last_off_center_ms >= STRAIGHT_CONFIRM_MS) {
    in_curve = false;
  }
}

void follow_line(int error) {
  update_mode(error);
  float kp = in_curve ? CURVE_KP : KP;
  float kd = in_curve ? CURVE_KD : KD;
  int speed = in_curve ? CURVE_SPEED : BASE_SPEED;

  float correction = kp*error + kd*(error - last_error);
  int left = speed + (int)correction;
  int right = speed - (int)correction;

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
  // Al recuperarla seguimos en modo curva hasta volver a ir centrados
  in_curve = true;
  last_off_center_ms = millis();
}
