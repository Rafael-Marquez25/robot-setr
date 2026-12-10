#include "Ultrasounds.h"

const byte PIN_TRIGGER = 13;
const byte PIN_ECHO = 12;
const float V_SOUND_AIR = 0.0343f; // cm/us

float distance = 0.0f;   
long duration  = 0; 
Ultrasounds ultrasounds = Ultrasounds(PIN_TRIGGER, PIN_ECHO);     

void setup() {
    Serial.begin(9600);  // Start serial communication
    ultrasounds.iniUltasounds();
}

void loop() {
    if(ultrasounds.getUltrasounds(distance)) {
        Serial.println("distancia: ");
        Serial.println(distance);
    }
    else {
        Serial.println("NO VALIDA");
    }

    delay(200);
}
