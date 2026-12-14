#include <FastLED.h>  
#include "led.h"


static CRGB leds[1];    //1 LED
static bool led_is_green = false;


void led_init() {

  FastLED.addLeds<NEOPIXEL, PIN_RGB_LED>(leds,1); //Inicializamos, ponemos el brillo.
  FastLED.setBrightness(LED_BRIGHTNESS);

  leds[0] = CRGB::Red;
  FastLED.show();
  led_is_green = false;
}

void update_led(bool line_visible) {
  if(line_visible == led_is_green) {    //led_is_green TRUE VERDE FALSE ROJo, si está roja y ya esta roja, o verde y ya está verde, no hacemos nada
    return;
  }

  if(line_visible) {
    leds[0] = CRGB::Green;
  } else {
    leds[0] = CRGB::Red;
  }
  FastLED.show();
  led_is_green = line_visible;
}