#include <Arduino_FreeRTOS.h>

#include "Ultrasounds.h"
#include "protocol.h"
#include "serial_link.h"
#include "motors.h"
#include "ir_sensor.h"
#include "line_control.h"
#include "led.h"

#define SERIAL_TASK_PERIOD_MS 30
#define SERIAL_TASK_PRIORITY 1
#define SERIAL_TASK_STACK 192

#define LINE_TASK_PERIOD_MS 30
#define LINE_TASK_PRIORITY 3
#define LINE_TASK_STACK 192

#define OBSTACLE_TASK_PERIOD_TICKS 4 // Aproximadamente 64 ms en el UNO
#define OBSTACLE_TASK_PRIORITY 2
#define OBSTACLE_TASK_STACK 160

#define SEARCH_TIMEOUT_MS 2000

static const byte PIN_TRIGGER = 13;
static const byte PIN_ECHO = 12;
static const float ULTRASOUND_MIN_CM = 2.0f;
static const float OBSTACLE_STOP_CM = 14.0f;

static Ultrasounds ultrasounds(PIN_TRIGGER, PIN_ECHO);

volatile bool race_started = false; // Lo activa el GO del ESP32
volatile bool race_finished = false;

// Vacía la cola tras cada valor: todos juntos no caben. SOLO desde serial_task
static void send_tuning_value(const char *code, int value) {
  send_event_value(code, value);
  serial_link_write_pending();
}

// Ajuste de los tres controladores y del cambio de modo
static void send_tuning() {
  send_tuning_value(EVT_KP, (int)(KP * TUNING_SCALE + 0.5));
  send_tuning_value(EVT_KD, (int)(KD * TUNING_SCALE + 0.5));
  send_tuning_value(EVT_SPEED, BASE_SPEED);
  send_tuning_value(EVT_SOFT_KP, (int)(SOFT_KP * TUNING_SCALE + 0.5));
  send_tuning_value(EVT_SOFT_KD, (int)(SOFT_KD * TUNING_SCALE + 0.5));
  send_tuning_value(EVT_SOFT_SPEED, SOFT_SPEED);
  send_tuning_value(EVT_TIGHT_KP, (int)(TIGHT_KP * TUNING_SCALE + 0.5));
  send_tuning_value(EVT_TIGHT_KD, (int)(TIGHT_KD * TUNING_SCALE + 0.5));
  send_tuning_value(EVT_TIGHT_SPEED, TIGHT_SPEED);
  send_tuning_value(EVT_SOFT_ENTER, SOFT_ENTER_ERROR);
  send_tuning_value(EVT_TIGHT_ENTER, TIGHT_ENTER_ERROR);
  send_tuning_value(EVT_TIGHT_EXIT, TIGHT_EXIT_ERROR);
  send_tuning_value(EVT_TIGHT_EXIT_MS, TIGHT_EXIT_MS);
  send_tuning_value(EVT_STRAIGHT_ENTER, STRAIGHT_ENTER_ERROR);
  send_tuning_value(EVT_STRAIGHT_CONFIRM, STRAIGHT_CONFIRM_MS);
}

// TAREA COMUNICACION SERIAL
static void serial_task(void *params) {
  //Apuntamos cuando ha entrado
  TickType_t last_wake = xTaskGetTickCount();
  char frame[MAX_LEN_FRAME + 1];

  while(1) {
    if(serial_link_read(frame)) {
      // Si mandamos GO, la carrera EMPIEZA
      if(strcmp(frame, CMD_GO) == 0 && !race_started) {
        send_event(EVT_ACK);
        race_started = true; // Antes del ajuste: enviarlo tarda y no debe retrasar la salida
        send_tuning();
      }
    }
    serial_link_write_pending();
    xTaskDelayUntil(&last_wake, pdMS_TO_TICKS(SERIAL_TASK_PERIOD_MS));
  }

}

// TAREA SIGUE LINEAS
static void line_task(void *params) {
  //Apuntamos cuando ha entrado
  TickType_t last_wake = xTaskGetTickCount();
  struct ir_values ir;
  int error;
  int last_error = 0;
  bool line_visible;
  bool line_lost = false;
  TickType_t search_start = 0;

  while(1) {
    //MEDIR (TEMPORALMENTE, ELIMINAR), comprobar que cumple de verad cada 30ms
    static unsigned long last_ms = 0;
    unsigned long now_ms = millis();

    read_ir(&ir);
    line_visible = compute_line_error(&ir, &error);
    update_led(line_visible); //LED verde si tiene línea

    if(race_started && !race_finished) {
      //Aquí usamos el error para correguir los moores
      if (line_visible) {
        if (line_lost) {
          send_event(EVT_LINE_FOUND);
          line_lost = false;
        }
        if (error != 0) {
          last_error = error;
        }
        follow_line(error);
      } else {
        if(!line_lost) {
          send_event(EVT_LINE_LOST);
          send_event(EVT_SEARCH_START);
          search_start = xTaskGetTickCount();
          line_lost = true;
        }
        if (xTaskGetTickCount() - search_start < pdMS_TO_TICKS(SEARCH_TIMEOUT_MS)) {
          // Giramos hacia el lado donde la vimos por última vez
          search_line(last_error > 0);
        } else {
          stop_motors();
          race_finished = true;
          send_event(EVT_END_LAP); // Cerramos la vuelta aunque no haya LINE_FOUND
        }
      }
    }

    //Serial.println(now_ms - last_ms);
    last_ms = now_ms;
    xTaskDelayUntil(&last_wake, pdMS_TO_TICKS(LINE_TASK_PERIOD_MS));
  }
}

// TAREA OBSTÁCULO
static void obstacle_task(void *params) {
  TickType_t last_wake = xTaskGetTickCount();

  while(1) {
    if(race_started && !race_finished) {
      float distance_cm;
      if (ultrasounds.getUltrasounds(distance_cm) &&
          distance_cm >= ULTRASOUND_MIN_CM && distance_cm <= OBSTACLE_STOP_CM) {
        race_finished = true;
        stop_motors();
        send_event_value(EVT_OBSTACLE, static_cast<int>(distance_cm + 0.5f));
        send_event(EVT_END_LAP);
      }
    }
    xTaskDelayUntil(&last_wake, OBSTACLE_TASK_PERIOD_TICKS);
  }

}

void setup() {
  motors_init();
  serial_link_init();
  led_init();
  ultrasounds.iniUltasounds();

  xTaskCreate(serial_task, "serial", SERIAL_TASK_STACK, NULL, SERIAL_TASK_PRIORITY, NULL);
  xTaskCreate(line_task, "line", LINE_TASK_STACK, NULL, LINE_TASK_PRIORITY, NULL);
  xTaskCreate(obstacle_task, "obstacle", OBSTACLE_TASK_STACK, NULL, OBSTACLE_TASK_PRIORITY, NULL);
}

void loop() {

}
