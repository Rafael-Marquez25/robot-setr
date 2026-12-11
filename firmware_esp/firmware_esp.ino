#include "protocol.h"
#include "serial_link.h"

void setup() {
    Serial.begin(115200);
    serial_link_init();
    send_event(CMD_GO);
    Serial.println("GO enviado");
}

void loop() {
    char frame[MAX_LEN_FRAME + 1];

    if (serial_link_read(frame) && strcmp(frame, EVT_ACK) == 0) {
        Serial.println("ACK recibido");
    }
}
