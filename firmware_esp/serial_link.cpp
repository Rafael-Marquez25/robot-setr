#include "serial_link.h"

void serial_link_init() {
    const int rx_pin = 33;
    const int tx_pin = 4;
    // Conserva tramas durante las esperas de la conexión MQTT.
    Serial2.setRxBufferSize(2048);
    Serial2.begin(BAUD_RATE, SERIAL_8N1, rx_pin, tx_pin);
}

void send_event(const char *code) {
    Serial2.print(FRAME_START);
    Serial2.print(code);
    Serial2.print(FRAME_END);
    // {code}
}

void send_event_value(const char *code, int value) {
    Serial2.print(FRAME_START);
    Serial2.print(code);
    Serial2.print(VALUE_SEPARATOR);
    Serial2.print(value);
    Serial2.print(FRAME_END);
    //{code:value}
}

bool serial_link_read(char *frame) {
    static char buffer[MAX_LEN_FRAME + 1];
    static int len = 0;
    static bool inside_frame = false;

    while (Serial2.available() > 0) {
        // Leemos char a char
        char c = Serial2.read();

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
            if (len < MAX_LEN_FRAME && c >= ' ' && c <= '~') {
                buffer[len] = c;
                len++;
            } else {
                inside_frame = false;
            }
        }
    }
    return false;
}
