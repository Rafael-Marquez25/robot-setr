// P4 FollowLine (SETR) - Prueba sencilla de motores
// Driver de motores: STBY habilita, xIN1 = sentido, PWMx = velocidad (0-255)

#define PIN_STBY  3   // enable del driver
#define PIN_AIN1  7   // sentido motores DERECHOS (grupo A)
#define PIN_PWMA  5   // velocidad motores DERECHOS
#define PIN_BIN1  8   // sentido motores IZQUIERDOS (grupo B)
#define PIN_PWMB  6   // velocidad motores IZQUIERDOS

const int VEL = 255;            // empieza bajo; luego prueba a subirlo
const unsigned long T_MOV = 1500; // ms que dura cada movimiento

// vel > 0 -> adelante, vel < 0 -> atras, 0 -> parado
void motorDerecho(int vel) {
  digitalWrite(PIN_AIN1, vel >= 0 ? HIGH : LOW);
  int v = vel < 0 ? -vel : vel;
  analogWrite(PIN_PWMA, constrain(v, 0, 255));
}

void motorIzquierdo(int vel) {
  digitalWrite(PIN_BIN1, vel >= 0 ? HIGH : LOW);
  int v = vel < 0 ? -vel : vel;
  analogWrite(PIN_PWMB, constrain(v, 0, 255));
}

void parar() {
  motorDerecho(0);
  motorIzquierdo(0);
}

void prueba(const char *nombre, int velDer, int velIzq) {
  Serial.println(nombre);
  motorDerecho(velDer);
  motorIzquierdo(velIzq);
  delay(T_MOV);
  parar();
  delay(500);
}

void setup() {
  Serial.begin(9600);

  pinMode(PIN_STBY, OUTPUT);
  pinMode(PIN_AIN1, OUTPUT);
  pinMode(PIN_PWMA, OUTPUT);
  pinMode(PIN_BIN1, OUTPUT);
  pinMode(PIN_PWMB, OUTPUT);

  digitalWrite(PIN_STBY, HIGH);  // sin esto los motores no se mueven
  parar();

  Serial.println("Prueba de motores en 2 s...");
  delay(2000);
}

void loop() {
  prueba("Derecho adelante",    VEL,  0);
  prueba("Derecho atras",      -VEL,  0);
  prueba("Izquierdo adelante",    0,  VEL);
  prueba("Izquierdo atras",       0, -VEL);
  prueba("Ambos adelante",      VEL,  VEL);
  prueba("Ambos atras",        -VEL, -VEL);
  prueba("Giro sobre si mismo", VEL, -VEL);

  Serial.println("Fin de la secuencia, repito en 3 s");
  delay(3000);
}