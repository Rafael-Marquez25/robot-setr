#include <Arduino.h>

#ifndef ULTRASOUNDS_H
#define ULTRASOUNDS_H 

class Ultrasounds {
    private:
        int trigger_pin;
        int echo_pin; 
    public:
        Ultrasounds(const int trigger, const int echo);
        void iniUltasounds();
        bool getUltrasounds(float &distance);
};

#endif