#ifndef MOTORS_H
#define MOTORS_H

#include <Arduino.h>

#define PIN_MOTOR_STBY 3
#define PIN_MOTOR_AIN_1 7   // Dirección motores derechos
#define PIN_MOTOR_PWMA 5    // Velocidad motores derechos
#define PIN_MOTOR_BIN_1 8   // Dirección motores izquierdos
#define PIN_MOTOR_PWMB 6    // Velocidad motores izquierdos

#define MAX_PWM 255

// Empezamos con los motores parados
void motors_init();

// En ambos, > 0 adelante, < 0, hacia atrás, 0 parado
void set_right_motor(int speed);
void set_left_motor(int speed);

// Paramos
void stop_motors();


#endif //MOTORS_H