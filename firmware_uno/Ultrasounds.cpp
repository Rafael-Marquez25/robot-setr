#include "Ultrasounds.h"

Ultrasounds::Ultrasounds(const int trigger, const int echo) {
    trigger_pin = trigger;
    echo_pin = echo;
}

void Ultrasounds::iniUltasounds() {
    pinMode(trigger_pin, OUTPUT);
    digitalWrite(trigger_pin, LOW);

    pinMode(echo_pin, INPUT);
}

bool Ultrasounds::getUltrasounds(float &distance) {
    digitalWrite(trigger_pin, HIGH);
    delayMicroseconds(10);
    digitalWrite(trigger_pin, LOW);

    unsigned long duration = pulseIn(echo_pin, HIGH, 5000);

    if (duration == 0) {
        return false;
    }

    distance = (duration * 0.0343) / 2;
    return true;
}