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
#define EVT_KP "KP"
#define EVT_KD "KD"
#define EVT_SPEED "BS" // Se manda el último: con él la ESP publica los tres
#define TUNING_SCALE 1000

#endif //PROTOCOL_H
