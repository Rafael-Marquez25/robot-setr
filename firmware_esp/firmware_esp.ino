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
// Fuera del topic oficial: el ajuste no es un mensaje de la wiki.
constexpr char MQTT_TUNING_TOPIC[] = "/SETR/2026/" MQTT_TEAM_ID "/ajuste";
constexpr uint32_t WIFI_RETRY_MS = 10000;
constexpr uint32_t MQTT_RETRY_MS = 5000;
constexpr uint32_t MQTT_KEEPALIVE_MS = 60000;
constexpr unsigned long LAP_PING_PERIOD_US = 4000000UL;

static WiFiClient client;
static Adafruit_MQTT_Client mqtt(&client, MQTT_SERVER, MQTT_PORT);
static uint32_t last_wifi_attempt_ms;
static uint32_t last_mqtt_attempt_ms;
static uint32_t last_mqtt_activity_ms;

static bool lap_start_attempted = false;
static bool lap_active = false;
static uint32_t lap_started_at_ms;
static bool end_lap_pending = false;
static uint32_t end_lap_ms;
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

// En el orden en que los envía el UNO: KP, KD y velocidad de cada modo, y el cambio de modo.
static const char *const TUNING_CODES[] = {
    EVT_KP, EVT_KD, EVT_SPEED,
    EVT_SOFT_KP, EVT_SOFT_KD, EVT_SOFT_SPEED,
    EVT_TIGHT_KP, EVT_TIGHT_KD, EVT_TIGHT_SPEED,
    EVT_SOFT_ENTER, EVT_TIGHT_ENTER, EVT_TIGHT_EXIT,
    EVT_TIGHT_EXIT_MS, EVT_STRAIGHT_ENTER, EVT_STRAIGHT_CONFIRM,
};
constexpr size_t TUNING_COUNT = sizeof(TUNING_CODES) / sizeof(TUNING_CODES[0]);
constexpr size_t TUNING_GAINS = 9; // Los primeros son de los modos, de tres en tres

// Listas sin nombres de campo para que el mensaje sea corto: ver la telemetría.
static void publish_tuning(const uint32_t *values) {
    static const char *const MODES[] = {"recta", "suave", "cerrada"};
    JsonDocument message;
    for (size_t i = 0; i < TUNING_GAINS; i++) {
        if (i % 3 == 2) {
            message[MODES[i / 3]][i % 3] = values[i];
        } else {
            message[MODES[i / 3]][i % 3] = values[i] / static_cast<double>(TUNING_SCALE);
        }
    }
    for (size_t i = TUNING_GAINS; i < TUNING_COUNT; i++) {
        message["cambio"][i - TUNING_GAINS] = values[i];
    }
    publish_message(MQTT_TUNING_TOPIC, message, "ajuste", MQTT_QOS_1);
}

// Guarda un valor del ajuste y, con el último, lo publica si han llegado todos.
static bool handle_tuning(const char *code, uint32_t value) {
    static uint32_t values[TUNING_COUNT];
    static uint32_t received = 0; // Un bit por valor

    for (size_t i = 0; i < TUNING_COUNT; i++) {
        if (strcmp(code, TUNING_CODES[i]) != 0) {
            continue;
        }
        values[i] = value;
        received |= 1UL << i;
        if (i == TUNING_COUNT - 1) {
            if (received == (1UL << TUNING_COUNT) - 1) {
                publish_tuning(values);
            } else {
                Serial.println("Ajuste incompleto, no se publica");
            }
            received = 0;
        }
        return true;
    }
    return false;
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

// Se reintenta hasta recibir el PUBACK: sin END_LAP la vuelta no es válida.
// Si solo se pierde la confirmación, puede llegar duplicado.
static void publish_pending_end_lap() {
    if (end_lap_pending && mqtt_ready() &&
        publish_event("END_LAP", "time", end_lap_ms)) {
        end_lap_pending = false;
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
            publish_event("OBSTACLE_DETECTED", "distance", value);
        } else if (strcmp(frame, EVT_VISIBLE_LINE) == 0 && value <= 1000) {
            publish_event("VISIBLE_LINE", "value", value);
        } else {
            return handle_tuning(frame, value);
        }
    } else if (strcmp(frame, EVT_ACK) == 0) {
        Serial.println("ACK recibido");
    } else if (strcmp(frame, EVT_LINE_LOST) == 0) {
        publish_event("LINE_LOST");
    } else if (strcmp(frame, EVT_END_LAP) == 0) {
        if (lap_active) {
            // El tiempo se fija aquí: los reintentos no lo alargan.
            end_lap_ms = millis() - lap_started_at_ms;
            lap_active = false;
            stop_lap_ping_timer();
            end_lap_pending = true;
        } else {
            Serial.println("EL ignorado: no hay una vuelta activa");
        }
    } else if (strcmp(frame, EVT_SEARCH_START) == 0) {
        publish_event("INIT_LINE_SEARCH");
    } else if (strcmp(frame, EVT_SEARCH_END) == 0) {
        publish_event("STOP_LINE_SEARCH");
    } else if (strcmp(frame, EVT_LINE_FOUND) == 0) {
        publish_event("LINE_FOUND");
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
    publish_pending_end_lap();
    try_start_lap();
}
