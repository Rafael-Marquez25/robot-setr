#include "protocol.h"
#include "serial_link.h"

bool race_started = false;

void setup() {
  serial_link_init();
}

void loop() {
  char frame[MAX_LEN_FRAME + 1];

  if (serial_link_read(frame)) {
    //Si mandamos GO, empezamos la carrera
    if (strcmp(frame, CMD_GO) == 0) {
      send_event(EVT_ACK);
      race_started = true;
    }
  }

  if (race_started) {
    // Sigue Líneas
  }
}
