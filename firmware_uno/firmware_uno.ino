#include <Arduino_FreeRTOS.h>

#include "protocol.h"
#include "serial_link.h"
#include "motors.h"
#include "ir_sensor.h"
#include "line_control.h"
#include "led.h"

#define SERIAL_TASK_PERIOD_MS 60
#define SERIAL_TASK_PRIORITY 1
#define SERIAL_TASK_STACK 128

#define LINE_TASK_PERIOD_MS 30
#define LINE_TASK_PRIORITY 3
#define LINE_TASK_STACK 192

#define OBSTACLE_TASK_PERIOD_MS 60
#define OBSTACLE_TASK_PRIORITY 2
#define OBSTACLE_TASK_STACK 160

volatile bool race_started = false;
volatile bool race_finished = false;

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
        race_started = true;
      }
    }
    xTaskDelayUntil(&last_wake, pdMS_TO_TICKS(SERIAL_TASK_PERIOD_MS));
  }

}

// TAREA SIGUE LINEAS
static void line_task(void *params) {
  //Apuntamos cuando ha entrado
  TickType_t last_wake = xTaskGetTickCount();
  struct ir_values ir;
  int error;
  bool line_visible;
  bool line_lost = false;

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
        line_lost = false;
        follow_line(error);
      } else {
        stop_motors();
        if(!line_lost) {
          send_event(EVT_LINE_LOST);
          line_lost = true;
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
      // Obstáculo (P20): medir, y si está cerca parar motores,
      // poner race_finished = true y enviar {OB:cm}
    }
    xTaskDelayUntil(&last_wake, pdMS_TO_TICKS(OBSTACLE_TASK_PERIOD_MS));
  }

}

void setup() {
  motors_init();
  serial_link_init();
  led_init();

  xTaskCreate(serial_task, "serial", SERIAL_TASK_STACK, NULL, SERIAL_TASK_PRIORITY, NULL);
  xTaskCreate(line_task, "line", LINE_TASK_STACK, NULL, LINE_TASK_PRIORITY, NULL);
  xTaskCreate(obstacle_task, "obstacle", OBSTACLE_TASK_STACK, NULL, OBSTACLE_TASK_PRIORITY, NULL);
}

void loop() {

}