#include "protocol.h"

void setup() {
    Serial.begin(BAUD_RATE);
    delay(1200);

    Serial.print("{ACK}{LL}{OB:");
    delay(500);
    Serial.print("7}");
    Serial.print("{OB:abc}{LLxxxxxxxxxxxxxxxxxx}{SS}{SE}{LF}{VL:905}");
    delay(1200);
    Serial.print("{EL}{EL}");
}

void loop() {}
