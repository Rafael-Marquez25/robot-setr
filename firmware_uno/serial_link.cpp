#include "serial_link.h"

void serial_link_init() {
    Serial.begin(BAUD_RATE);
}

void send_event(const char *code) {
    Serial.print(FRAME_START);
    Serial.print(code);
    Serial.print(FRAME_END);
    // {code}
}

void send_event_value(const char *code, int value) {
    Serial.print(FRAME_START);
    Serial.print(code);
    Serial.print(VALUE_SEPARATOR);
    Serial.print(value);
    Serial.print(FRAME_END);
    //{code:value}
}

bool serial_link_read(char *frame) {
    static char buffer[MAX_LEN_FRAME + 1];
    static int len = 0;
    static bool inside_frame = false;

    while (Serial.available() > 0) {
        // Leemos char a char
        char c = Serial.read();

        if (c == FRAME_START) {
            inside_frame = true;
            len = 0;
        } else if (inside_frame && c == FRAME_END) {
            //FIN
            buffer[len] = '\0';
            strcpy(frame, buffer);
            inside_frame = false;

            return true;
        } else if (inside_frame) {
            // Si llega letra noral estando dentro, guadamos en el buffer
            if (len < MAX_LEN_FRAME) {
                buffer[len] = c;
                len++;
            } else {
                inside_frame = false;
            }
        }
    }
    return false;
}