#include <Arduino.h>
#include "constants.h"

#include "tick_system/tick_controller.h"
#include "sensor_environment.h"
#include "device_status_manager.h"
#include "protocol.h"

/*
    this file generates sensor data this is designed to be used for the virtual node
*/






namespace SensorManager{



    TickController tick_controller;
    float current_delta_time;


    float temperature = 0;
    float humidity = 0;
    float carbon_dioxide = 0;
    float natrual_gas = 0;
    float carbon_monoxide = 0;
    float smoke = 0;




    float randomFloat(float min, float max) {
        return random(min * 100, max * 100) / 100.0f;
    }



    void generateNormalReadings() {
        float temp_base = 22.0f;
        float humidity_base = 55.0f;
        float co2_base = 400.0f;
        float gas_base = 0.1f;
        float co_base = 0.1f;
        float smoke_base = 0.05f;

        float temp_increment = randomFloat(-1.0f, 1.0f);
        float humidity_increment = randomFloat(-3.0f, 3.0f);
        float co2_increment = randomFloat(-50.0f, 50.0f);
        float gas_increment = randomFloat(0.0f, 0.4f);
        float co_increment = randomFloat(0.0f, 0.4f);
        float smoke_increment = randomFloat(-0.03f, 0.2f);

        temperature = temp_base + temp_increment;
        humidity = humidity_base + humidity_increment;
        carbon_dioxide = co2_base + co2_increment;
        natrual_gas = gas_base + gas_increment;
        carbon_monoxide = co_base + co_increment;
        smoke = smoke_base + smoke_increment;
    }


    void generateDangerousReadings() {
        float temp_base = 37;
        float humidity_base = 20;
        float co2_base = 3000;
        float gas_base = 17.5;
        float co_base = 1002.3;
        float smoke_base = 20.2;

        float temp_increment = randomFloat(-1.0f, 1.0f);
        float humidity_increment = randomFloat(-3.0f, 3.0f);
        float co2_increment = randomFloat(-50.0f, 50.0f);
        float gas_increment = randomFloat(0.0f, 0.4f);
        float co_increment = randomFloat(0.0f, 0.4f);
        float smoke_increment = randomFloat(-0.5f, 1.0f);

        temperature = temp_base + temp_increment;
        humidity = humidity_base + humidity_increment;
        carbon_dioxide = co2_base + co2_increment;
        natrual_gas = gas_base + gas_increment;
        carbon_monoxide = co_base + co_increment;
        smoke = smoke_base + smoke_increment;
    }





    void init(){

    }


    void loop(){

        // ensure that this loop only runs once every 0.5 seconds
        current_delta_time += tick_controller.get_elapsed();
        if (current_delta_time <= 0.5) return;
        current_delta_time = 0;

        if (DeviceStatusManager::current_state == DEVICE_STATUS_DANGER) {
            generateDangerousReadings();
        }else{
            generateNormalReadings();
        }  

    }


}