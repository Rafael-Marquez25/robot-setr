#ifndef SERIAL_LINK_H
#define SERIAL_LINK_H

#include <Arduino.h>
#include "protocol.h"

// Abrimos puerto serial con BAUD
void serial_link_init();

// Enviamos {LL}
void send_event(const char *code);

// Enviamos {OB:7}
void send_event_value(const char *code, int value);

// Leemos lo que llega cada loop sin bloquearnos, true cuando tenemos mensaje completo
// Tiene qe tener sitio para MAX_LEN_FRAME +1
bool serial_link_read(char *frame);


#endif // SERIAL_LINK_H