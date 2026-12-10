#include <WiFi.h>
#include <Adafruit_MQTT.h>
#include <Adafruit_MQTT_Client.h>

#include "password.h"

// Define MQTT_TEAM_ID en password.h para usar el ID oficial del equipo.
#ifndef MQTT_TEAM_ID
#define MQTT_TEAM_ID "01"
#endif

constexpr char MQTT_SERVER[] = "193.147.79.117";
constexpr uint16_t MQTT_PORT = 21883;
constexpr char MQTT_TOPIC[] = "/SETR/2026/" MQTT_TEAM_ID "/";
constexpr char TEST_MESSAGE[] = "hello world!";
constexpr unsigned long PUBLISH_INTERVAL_MS = 4000;

WiFiClient client;
Adafruit_MQTT_Client mqtt(&client, MQTT_SERVER, MQTT_PORT);
Adafruit_MQTT_Publish testPublisher(&mqtt, MQTT_TOPIC, MQTT_QOS_1);

void connectWiFi() {
    Serial.println("Conectando a eduroam...");
    WiFi.disconnect(true);
    WiFi.mode(WIFI_STA);
    WiFi.begin("eduroam", WPA2_AUTH_PEAP, EAP_IDENTITY, EAP_USERNAME, EAP_PASSWORD);

    while (WiFi.status() != WL_CONNECTED) {
        delay(500);
        Serial.print('.');
    }

    Serial.println();
    Serial.print("IP del ESP32: ");
    Serial.println(WiFi.localIP());
}

void setup() {
    Serial.begin(115200);
    Serial.printf("mosquitto_sub -v -h %s -p %u -t '%s'\n",
                  MQTT_SERVER, MQTT_PORT, MQTT_TOPIC);
    connectWiFi();
}

void loop() {
    if (WiFi.status() != WL_CONNECTED) {
        mqtt.disconnect();
        connectWiFi();
    }

    if (!mqtt.connected()) {
        Serial.printf("Conectando al broker MQTT %s:%u...\n", MQTT_SERVER, MQTT_PORT);
        const int8_t result = mqtt.connect();
        if (result != 0) {
            Serial.println(mqtt.connectErrorString(result));
            mqtt.disconnect();
            delay(1000);
            return;
        }
    }

    if (testPublisher.publish(TEST_MESSAGE)) {
        Serial.printf("Broker confirmó %s %s\n", MQTT_TOPIC, TEST_MESSAGE);
    } else {
        Serial.println("Fallo al publicar por MQTT. Reintentando...");
        mqtt.disconnect();
    }

    delay(PUBLISH_INTERVAL_MS);
}
