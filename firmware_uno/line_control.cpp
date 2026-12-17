#include "line_control.h"
#include "motors.h"
#include "ir_sensor.h"

static int last_error = 0;
enum LineMode { STRAIGHT, SOFT_CURVE, TIGHT_CURVE };

static LineMode mode = SOFT_CURVE; // Empezamos en suave hasta confirmar recta
static unsigned long last_off_center_ms = 0; // Última vez que no íbamos centrados
static unsigned long last_tight_ms = 0;      // Última vez que el error era de curva cerrada

// Elige el controlador según el error, sin saltar de uno a otro continuamente
static void update_mode(int error) {
  unsigned long now = millis();
  int deviation = abs(error);

  if (deviation >= STRAIGHT_ENTER_ERROR) {
    last_off_center_ms = now;
  }
  if (deviation >= TIGHT_EXIT_ERROR) {
    last_tight_ms = now;
  }

  if (deviation > TIGHT_ENTER_ERROR) {
    mode = TIGHT_CURVE;
  } else if (mode == TIGHT_CURVE) {
    // De cerrada se pasa siempre a suave, nunca directamente a recta
    if (now - last_tight_ms >= TIGHT_EXIT_MS) {
      mode = SOFT_CURVE;
    }
  } else if (deviation > SOFT_ENTER_ERROR) {
    mode = SOFT_CURVE;
  } else if (now - last_off_center_ms >= STRAIGHT_CONFIRM_MS) {
    mode = STRAIGHT;
  }
}

void follow_line(int error) {
  float kp = KP;
  float kd = KD;
  int speed = BASE_SPEED;

  update_mode(error);
  if (mode == SOFT_CURVE) {
    kp = SOFT_KP;
    kd = SOFT_KD;
    speed = SOFT_SPEED;
  } else if (mode == TIGHT_CURVE) {
    kp = TIGHT_KP;
    kd = TIGHT_KD;
    speed = TIGHT_SPEED;
  }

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
  // Al recuperarla empezamos en curva cerrada
  mode = TIGHT_CURVE;
  last_off_center_ms = millis();
  last_tight_ms = last_off_center_ms;
}
