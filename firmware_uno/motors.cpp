#include "motors.h"

// Interna, hace que se mueva segun la direccion y el PWM
static void set_motor(int dir_pin, int pwm_pin, int speed) {
  int pwm = constrain(abs(speed), 0, MAX_PWM); //Limitamos de 0 a 255

  //Adelante
  if (speed >= 0) {
    digitalWrite(dir_pin, HIGH);
  } else {  //Atrás
    digitalWrite(dir_pin, LOW);
  }
  // Velocidad
  analogWrite(pwm_pin, pwm);
}

void motors_init() {
  pinMode(PIN_MOTOR_STBY, OUTPUT);
  pinMode(PIN_MOTOR_AIN_1, OUTPUT);
  pinMode(PIN_MOTOR_PWMA, OUTPUT);
  pinMode(PIN_MOTOR_BIN_1, OUTPUT);
  pinMode(PIN_MOTOR_PWMB, OUTPUT);

  stop_motors();
  digitalWrite(PIN_MOTOR_STBY, HIGH);
}

void set_right_motor(int speed) {
  set_motor(PIN_MOTOR_AIN_1, PIN_MOTOR_PWMA, speed);
}

void set_left_motor(int speed) {
  set_motor(PIN_MOTOR_BIN_1, PIN_MOTOR_PWMB, speed);
}

void stop_motors() {
  set_right_motor(0);
  set_left_motor(0);
}