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
#define SERIAL_TASK_STACK 160

#define LINE_TASK_PERIOD_MS 30
#define LINE_TASK_PRIORITY 3
#define LINE_TASK_STACK 192

#define OBSTACLE_TASK_PERIOD_TICKS 1 // ~16 ms: a 64 ms el coche avanzaba ~6 cm entre medidas y no paraba en 5-8 cm
#define OBSTACLE_TASK_PRIORITY 2
#define OBSTACLE_TASK_STACK 160
// Al parar se mide en cada ciclo (~16 ms) hasta que dos medidas seguidas difieren menos de
// STOPPED_DELTA_CM: el coche ya está quieto. Como mucho STOP_MAX_TICKS ciclos (~320 ms)
#define STOPPED_DELTA_CM 0.4f
#define STOP_MAX_TICKS 20

#define SEARCH_TIMEOUT_MS 5000 // La wiki da 5 s para recuperar la línea

static const byte PIN_TRIGGER = 13;
static const byte PIN_ECHO = 12;
static const float ULTRASOUND_MIN_CM = 2.0f;
static const float OBSTACLE_STOP_CM = 13.0f; // Al detectarlo aquí corta los motores; con la inercia se queda a unos 6 cm (la wiki pide 5-8 cm)

static Ultrasounds ultrasounds(PIN_TRIGGER, PIN_ECHO);

volatile bool race_started = false; // Lo activa el GO del ESP32
volatile bool race_finished = false;

// Lecturas de los IR durante la vuelta, para VISIBLE_LINE. Las cuenta line_task y las lee obstacle_task
static volatile uint16_t ir_reads = 0;
static volatile uint16_t ir_reads_visible = 0;

// Porcentaje de lecturas con línea, en décimas: 900 = 90.0 %
static int visible_line_tenths() {
  // Son de 2 bytes: sin sección crítica line_task podría cambiarlas a mitad de lectura
  taskENTER_CRITICAL();
  uint16_t total = ir_reads;
  uint16_t visible = ir_reads_visible;
  taskEXIT_CRITICAL();

  if (total == 0) {
    return 0;
  }
  return (int)(visible * 1000UL / total);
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
        race_started = true;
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
      ir_reads++;
      if (line_visible) {
        ir_reads_visible++;
      }
      //Aquí usamos el error para correguir los moores
      if (line_visible) {
        if (line_lost) {
          send_event(EVT_SEARCH_END);
          send_event(EVT_LINE_FOUND);
          line_lost = false;
        }
        // Solo si se ve claro hacia qué lado está: el ruido de ir centrados no debe cambiarlo
        if (abs(error) > SIDE_MIN_ERROR) {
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
          // Giramos como si la línea estuviera en el extremo donde la vimos por última vez
          follow_line(last_error > 0 ? IR_ERROR_MAX : -IR_ERROR_MAX);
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
        // La distancia que se envía es la real con el coche ya parado, no la de cuando la detectó.
        // OBSTACLE_DETECTED va antes de END_LAP: medimos solo hasta que está quieto para perder lo mínimo
        float stopped_cm = distance_cm; // Si no hay medidas válidas, la de la detección
        float previous_cm = distance_cm;
        for (int i = 0; i < STOP_MAX_TICKS; i++) {
          vTaskDelay(1);
          float measured;
          if (!ultrasounds.getUltrasounds(measured) || measured < ULTRASOUND_MIN_CM) {
            continue;
          }
          stopped_cm = measured;
          if (fabs(measured - previous_cm) < STOPPED_DELTA_CM) {
            break; // Dos medidas iguales: ya no se mueve
          }
          previous_cm = measured;
        }
        send_event_value(EVT_OBSTACLE, static_cast<int>(stopped_cm + 0.5f));
        send_event(EVT_END_LAP);
        // Detrás de END_LAP: si fuera antes, publicarlo alargaría el tiempo oficial
        send_event_value(EVT_VISIBLE_LINE, visible_line_tenths());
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
