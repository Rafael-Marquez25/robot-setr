#ifndef PROTOCOL_H
#define PROTOCOL_H

// SERIAL:
#define BAUD_RATE 9600
#define FRAME_START '{'
#define FRAME_END '}'
#define VALUE_SEPARATOR ':'
#define MAX_LEN_FRAME 16

// de la ESP al UNO
#define CMD_GO "GO"

// Uno a la ESP
#define EVT_ACK "ACK"
#define EVT_LINE_LOST "LL"
#define EVT_OBSTACLE "OB"
#define EVT_END_LAP "EL"
#define EVT_SEARCH_START "SS" //Buscamos la LINEA
#define EVT_SEARCH_END "SE"
#define EVT_LINE_FOUND "LF"
#define EVT_VISIBLE_LINE "VL"
// Ajuste con el que corre el UNO. KP y KD van multiplicados por TUNING_SCALE
// Recta
#define EVT_KP "KP"
#define EVT_KD "KD"
#define EVT_SPEED "BS"
// Curva suave
#define EVT_SOFT_KP "SP"
#define EVT_SOFT_KD "SD"
#define EVT_SOFT_SPEED "SV"
// Curva cerrada
#define EVT_TIGHT_KP "TP"
#define EVT_TIGHT_KD "TD"
#define EVT_TIGHT_SPEED "TV"
// Cambio de modo
#define EVT_SOFT_ENTER "M1"
#define EVT_TIGHT_ENTER "M2"
#define EVT_TIGHT_EXIT "M3"
#define EVT_TIGHT_EXIT_MS "M4"
#define EVT_STRAIGHT_ENTER "M5"
#define EVT_STRAIGHT_CONFIRM "M6" // Se manda el último: con él la ESP publica todo
#define TUNING_SCALE 1000

#endif //PROTOCOL_H
