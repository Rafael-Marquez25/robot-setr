#include <WiFi.h>
#include <Adafruit_MQTT.h>
#include <Adafruit_MQTT_Client.h>
#include <ArduinoJson.h>
#include <TimerOne.h>
#include <errno.h>

#include "password.h"
#include "protocol.h"
#include "serial_link.h"

#if !defined(MQTT_TEAM_ID) || !defined(MQTT_TEAM_NAME)
#error "Define MQTT_TEAM_ID y MQTT_TEAM_NAME en firmware_esp/password.h"
#endif

constexpr char MQTT_SERVER[] = "193.147.79.117";
constexpr uint16_t MQTT_PORT = 21883;
constexpr char MQTT_TOPIC[] = "/SETR/2026/" MQTT_TEAM_ID "/";
constexpr uint32_t WIFI_RETRY_MS = 10000;
constexpr uint32_t MQTT_RETRY_MS = 500;
constexpr uint32_t MQTT_KEEPALIVE_MS = 60000;
constexpr unsigned long LAP_PING_PERIOD_US = 4000000UL;
constexpr uint8_t EVENT_QUEUE_LEN = 64;

struct pending_event {
    const char *action;
    const char *field; // nullptr si no lleva valor
    uint32_t value;
};

static WiFiClient client;
static Adafruit_MQTT_Client mqtt(&client, MQTT_SERVER, MQTT_PORT);
static uint32_t last_wifi_attempt_ms;
static uint32_t last_mqtt_attempt_ms;
static uint32_t last_mqtt_activity_ms;

static bool lap_start_attempted = false;
static bool lap_active = false;
static uint32_t lap_started_at_ms;
static pending_event event_queue[EVENT_QUEUE_LEN];
static uint8_t event_queue_head = 0;
static uint8_t event_queue_count = 0;
static volatile bool lap_ping_pending = false;

static void on_lap_ping_timer() {
    lap_ping_pending = true;
}

static void stop_lap_ping_timer() {
    Timer1.stop();
    lap_ping_pending = false;
}

static void maintain_connection() {
    const uint32_t now = millis();
    if (WiFi.status() != WL_CONNECTED) {
        client.stop();
        if (now - last_wifi_attempt_ms >= WIFI_RETRY_MS) {
            last_wifi_attempt_ms = now;
            WiFi.reconnect();
        }
        return;
    }

    if (!mqtt.connected()) {
        if (now - last_mqtt_attempt_ms >= MQTT_RETRY_MS) {
            const int8_t result = mqtt.connect();
            last_mqtt_attempt_ms = millis();
            if (result == 0) {
                last_mqtt_activity_ms = last_mqtt_attempt_ms;
                Serial.println("MQTT conectado");
            } else {
                client.stop();
                Serial.println(mqtt.connectErrorString(result));
            }
        }
        return;
    }

    // PINGREQ mantiene la sesión MQTT abierta durante los períodos sin eventos.
    if (now - last_mqtt_activity_ms >= MQTT_KEEPALIVE_MS) {
        if (mqtt.ping(1)) {
            last_mqtt_activity_ms = millis();
        } else {
            client.stop();
            Serial.println("Broker MQTT sin respuesta");
        }
    }
}

static bool mqtt_ready() {
    return WiFi.status() == WL_CONNECTED && mqtt.connected();
}

static bool publish_message(const char *topic, const JsonDocument &message,
                            const char *action, uint8_t qos) {
    if (!mqtt_ready()) {
        Serial.printf("Evento descartado sin conexión MQTT: %s\n", action);
        return false;
    }

    char payload[256];
    const size_t length = serializeJson(message, payload, sizeof(payload));
    if (message.overflowed() || length >= sizeof(payload)) {
        Serial.printf("No se pudo construir el JSON de %s\n", action);
        return false;
    }

    if (mqtt.publish(topic, payload, qos)) {
        last_mqtt_activity_ms = millis();
        Serial.println(payload);
        return true;
    }

    client.stop();
    Serial.printf("Error al publicar %s por MQTT\n", action);
    return false;
}

static bool publish_event(const char *action, const char *field = nullptr,
                          uint32_t value = 0, uint8_t qos = MQTT_QOS_1) {
    JsonDocument message;
    message["team_name"] = MQTT_TEAM_NAME;
    message["id"] = MQTT_TEAM_ID;
    message["action"] = action;
    if (field != nullptr && strcmp(field, "value") == 0) {
        message["value"] = value / 10.0;
    } else if (field != nullptr) {
        message[field] = value;
    }
    return publish_message(MQTT_TOPIC, message, action, qos);
}

static void publish_pending_ping() {
    if (!lap_active) {
        return;
    }

    noInterrupts();
    const bool ping_due = lap_ping_pending;
    lap_ping_pending = false;
    interrupts();

    if (ping_due) {
        publish_event("PING", "time", millis() - lap_started_at_ms, MQTT_QOS_0);
    }
}

// Los eventos del UNO esperan aquí: si MQTT se corta, se envían al reconectar.
static void queue_event(const char *action, const char *field = nullptr, uint32_t value = 0) {
    // Antes de START_LAP solo pueden ser restos de una vuelta anterior al reinicio del ESP.
    if (!lap_start_attempted) {
        Serial.printf("Evento ignorado antes de la vuelta: %s\n", action);
        return;
    }

    // El último hueco se reserva para END_LAP: sin él la vuelta no es válida.
    const bool is_end_lap = strcmp(action, "END_LAP") == 0;
    uint8_t limit;
    if (is_end_lap) {
        limit = EVENT_QUEUE_LEN;
    } else {
        limit = EVENT_QUEUE_LEN - 1;
    }
    if (event_queue_count >= limit) {
        Serial.printf("Cola llena, evento descartado: %s\n", action);
        return;
    }

    event_queue[(event_queue_head + event_queue_count) % EVENT_QUEUE_LEN] = {action, field, value};
    event_queue_count++;
}

// Envía uno por pasada, en orden, y solo lo saca de la cola al recibir el PUBACK.
// Si solo se pierde la confirmación, puede llegar duplicado.
static void publish_pending_events() {
    if (event_queue_count == 0 || !mqtt_ready()) {
        return;
    }

    const pending_event &event = event_queue[event_queue_head];
    if (publish_event(event.action, event.field, event.value)) {
        event_queue_head = (event_queue_head + 1) % EVENT_QUEUE_LEN;
        event_queue_count--;
    }
}

static void try_start_lap() {
    if (lap_start_attempted || !mqtt_ready()) {
        return;
    }

    // Si se pierde la confirmación, repetir el envío podría duplicar START_LAP.
    lap_start_attempted = true;
    Timer1.restart();
    const uint32_t started_at_ms = millis();
    Timer1.start();
    if (!publish_event("START_LAP") || !mqtt_ready()) {
        stop_lap_ping_timer();
        Serial.println("Arranque cancelado. Reinicia el ESP para volver a intentarlo.");
        return;
    }

    lap_ping_pending = false;
    lap_started_at_ms = started_at_ms;
    lap_active = true;
    send_event(CMD_GO);
    Serial.println("GO enviado");
    publish_event("PING", "time", 0, MQTT_QOS_0);
}

static bool parse_value(const char *text, uint32_t &value) {
    if (*text == '\0' || text[strspn(text, "0123456789")] != '\0') {
        return false;
    }

    errno = 0;
    const unsigned long parsed = strtoul(text, nullptr, 10);
    if (errno == ERANGE || parsed > UINT32_MAX) {
        return false;
    }
    value = parsed;
    return true;
}

static bool handle_frame(char *frame) {
    char *separator = strchr(frame, VALUE_SEPARATOR);
    if (separator != nullptr) {
        *separator = '\0';
        uint32_t value;
        if (!parse_value(separator + 1, value)) {
            return false;
        }

        if (strcmp(frame, EVT_OBSTACLE) == 0 && value > 0) {
            queue_event("OBSTACLE_DETECTED", "distance", value);
        } else if (strcmp(frame, EVT_VISIBLE_LINE) == 0 && value <= 1000) {
            queue_event("VISIBLE_LINE", "value", value);
        } else {
            return false;
        }
    } else if (strcmp(frame, EVT_ACK) == 0) {
        Serial.println("ACK recibido");
    } else if (strcmp(frame, EVT_LINE_LOST) == 0) {
        queue_event("LINE_LOST");
    } else if (strcmp(frame, EVT_END_LAP) == 0) {
        if (lap_active) {
            // El tiempo se fija aquí: los reintentos no lo alargan.
            queue_event("END_LAP", "time", millis() - lap_started_at_ms);
            lap_active = false;
            stop_lap_ping_timer();
        } else {
            Serial.println("EL ignorado: no hay una vuelta activa");
        }
    } else if (strcmp(frame, EVT_SEARCH_START) == 0) {
        queue_event("INIT_LINE_SEARCH");
    } else if (strcmp(frame, EVT_SEARCH_END) == 0) {
        queue_event("STOP_LINE_SEARCH");
    } else if (strcmp(frame, EVT_LINE_FOUND) == 0) {
        queue_event("LINE_FOUND");
    } else {
        return false;
    }
    return true;
}

void setup() {
    Serial.begin(115200);
    serial_link_init();

    // TimerOne 1.2 (953f240): initialize(1) fija un tick de 1 µs en ESP32.
    Timer1.initialize(1);
    Timer1.attachInterrupt(on_lap_ping_timer);
    Timer1.setPeriod(LAP_PING_PERIOD_US);
    Timer1.stop();

    client.setConnectionTimeout(1000);
    last_wifi_attempt_ms = millis();
    last_mqtt_attempt_ms = last_wifi_attempt_ms - MQTT_RETRY_MS;
    WiFi.mode(WIFI_STA);
    WiFi.begin("eduroam", WPA2_AUTH_PEAP, EAP_IDENTITY, EAP_USERNAME, EAP_PASSWORD);
    Serial.println("Conectando a eduroam");
}

void loop() {
    char frame[MAX_LEN_FRAME + 1];
    while (serial_link_read(frame)) {
        if (!handle_frame(frame)) {
            Serial.println("Trama serie inválida");
        }
    }
    publish_pending_ping();
    maintain_connection();
    publish_pending_events();
    try_start_lap();
}
