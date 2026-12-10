const byte PIN_TRIGGER = 13;
const byte PIN_ECHO = 12;
const float V_SOUND_AIR = 0.0343f; // cm/us

float distance = 0.0f;   
long duration  = 0;      

void setup() {
  Serial.begin(9600);  // Start serial communication
  pinMode(PIN_TRIGGER, OUTPUT);
  pinMode(PIN_ECHO, INPUT);

  // Ensure LOW in trigger at start 
  digitalWrite(PIN_TRIGGER, LOW);
  Serial.println("Waiting 2 seconds to stabilize ultrasonic sensor...");
  delay(2000);
}

void loop() {
  // Pulse generation in trigger
  digitalWrite(PIN_TRIGGER, HIGH);
  delayMicroseconds(10);
  digitalWrite(PIN_TRIGGER, LOW);

  // Read pulse duration and compute distance
  duration = pulseIn(PIN_ECHO, HIGH);
  distance = (duration * V_SOUND_AIR) / 2.0f;

  Serial.print("Distance: ");
  Serial.print(distance, 2);  // show 2 decimals
  Serial.println(" cm");

  delay(500);  // small delay between readings
}
