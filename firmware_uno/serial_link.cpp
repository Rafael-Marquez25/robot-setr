#include "serial_link.h"

#include <Arduino_FreeRTOS.h>
#include <queue.h>

#define EVENT_QUEUE_LEN 8

struct serial_event {
    const char *code;
    int value;
    bool has_value;
};

// Las tareas dejan aquí sus eventos y solo serial_task escribe en el puerto
static QueueHandle_t event_queue = NULL;

void serial_link_init() {
    Serial.begin(BAUD_RATE);
    event_queue = xQueueCreate(EVENT_QUEUE_LEN, sizeof(struct serial_event));
}

static bool enqueue_event(const char *code, int value, bool has_value) {
    struct serial_event event = {code, value, has_value};

    // Espera 0: si la cola está llena, no frenamos a la tarea que avisa
    return event_queue != NULL && xQueueSend(event_queue, &event, 0) == pdPASS;
}

bool send_event(const char *code) {
    return enqueue_event(code, 0, false);
}

bool send_event_value(const char *code, int value) {
    return enqueue_event(code, value, true);
}

void serial_link_write_pending() {
    struct serial_event event;

    while (event_queue != NULL && xQueueReceive(event_queue, &event, 0) == pdPASS) {
        Serial.print(FRAME_START);
        Serial.print(event.code);
        if (event.has_value) {
            Serial.print(VALUE_SEPARATOR);
            Serial.print(event.value);
        }
        Serial.print(FRAME_END);
        // {code} o {code:value}
    }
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