#ifndef LED_H
#define LED_H

#include <Arduino.h>

#define PIN_RGB_LED 4
#define LED_BRIGHTNESS 80


void led_init();
void update_led(bool line_visible);

#endif  //LED_H