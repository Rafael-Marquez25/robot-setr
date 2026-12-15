#ifndef SERIAL_LINK_H
#define SERIAL_LINK_H

#include <Arduino.h>
#include "protocol.h"

// Abrimos puerto serial con BAUD y creamos la cola de eventos
void serial_link_init();

// Dejan el evento en la cola sin bloquear. false si no cabe
// {LL}
bool send_event(const char *code);

// {OB:7}
bool send_event_value(const char *code, int value);

// Escribe los eventos de la cola. SOLO se llama desde serial_task
void serial_link_write_pending();

// Leemos lo que llega cada loop sin bloquearnos, true cuando tenemos mensaje completo
// Tiene qe tener sitio para MAX_LEN_FRAME +1
bool serial_link_read(char *frame);


#endif // SERIAL_LINK_H