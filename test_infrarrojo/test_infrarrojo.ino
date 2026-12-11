#define PIN_ITR20001_LEFT   A2
#define PIN_ITR20001_MIDDLE A1
#define PIN_ITR20001_RIGHT  A0

void setup() {
  Serial.begin(9600);
}

void loop() {
  int izq = analogRead(PIN_ITR20001_LEFT);
  Serial.print("Infra-rojo IZQ \n");
  Serial.print(izq); 
  Serial.print("\n");

  int der = analogRead(PIN_ITR20001_RIGHT);
  Serial.print("Infra-rojo DER \n");
  Serial.print(der); 
  Serial.print("\n");

  int cen = analogRead(PIN_ITR20001_MIDDLE);
  Serial.print("Infra-rojo CENTRO \n");
  Serial.print(cen); 
  Serial.print("\n");
  delay(200);
}