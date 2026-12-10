#include <Arduino.h>

#include "sequence_manager.h"
#include "tick_system/transition_ease_in_out.h"
#include "led_controller.h"
#include "config.h"




namespace SequenceWarning{

    // WARNING alternates green and red (PK's device-state map). The swap is
    // 1 Hz with soft edges, so it differs from the 2 Hz sharp red DANGER blink
    // by rhythm as well as colour, and from the 0.5 Hz NORMAL breathe

    const float WARNING_FADE_S = 0.15f;
    const float WARNING_HALF_PERIOD_S = 0.5f;


    void step_1(void* ctx){
        LEDController::transition_red_led(1, WARNING_FADE_S);
        LEDController::transition_green_led(0, WARNING_FADE_S);
        LEDController::transition_blue_led(0, WARNING_FADE_S);
    }


    void step_2(void* ctx){
        LEDController::transition_red_led(0, WARNING_FADE_S);
        LEDController::transition_green_led(1, WARNING_FADE_S);
        LEDController::transition_blue_led(0, WARNING_FADE_S);
    }




    void init(){

        SequenceManager::flush_steps(); // flush the steps before adding the new ones


        SequenceManager::sequence_steps[0].func = step_1;
        SequenceManager::sequence_steps[0].cooldown = WARNING_HALF_PERIOD_S;


        SequenceManager::sequence_steps[1].func = step_2;
        SequenceManager::sequence_steps[1].cooldown = WARNING_HALF_PERIOD_S;


        // a warned room is not yet dangerous itself, keep the normal rate
        Config::broadcast_cooldown_duration_ms = BROADCAST_INTERVAL_NORMAL;

    }
}
