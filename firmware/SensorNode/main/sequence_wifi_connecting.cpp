#include <Arduino.h>

#include "sequence_manager.h"
#include "tick_system/transition_ease_in_out.h"
#include "led_controller.h"






namespace SequenceWifiConnecting{



    // no Wi-Fi is a blue DOUBLE pulse (on, off, on, long off) rather than a
    // breathe, so it differs from the NORMAL green breathe by rhythm and not
    // only by colour (EIA: do not rely on colour alone)

    const float PULSE_FADE_S = 0.08f;


    void pulse_on(void* ctx){
        LEDController::transition_red_led(0, PULSE_FADE_S);
        LEDController::transition_green_led(0, PULSE_FADE_S);
        LEDController::transition_blue_led(1, PULSE_FADE_S);
    }


    void pulse_off(void* ctx){
        LEDController::transition_red_led(0, PULSE_FADE_S);
        LEDController::transition_green_led(0, PULSE_FADE_S);
        LEDController::transition_blue_led(0, PULSE_FADE_S);
    }




    void init(){

        SequenceManager::flush_steps(); // flush the steps before adding the new ones


        // 0.2 on, 0.2 off, 0.2 on, 1.0 off  -> one double pulse every 1.6 s
        SequenceManager::sequence_steps[0].func = pulse_on;
        SequenceManager::sequence_steps[0].cooldown = 0.2;

        SequenceManager::sequence_steps[1].func = pulse_off;
        SequenceManager::sequence_steps[1].cooldown = 0.2;

        SequenceManager::sequence_steps[2].func = pulse_on;
        SequenceManager::sequence_steps[2].cooldown = 0.2;

        SequenceManager::sequence_steps[3].func = pulse_off;
        SequenceManager::sequence_steps[3].cooldown = 1.0;

    }
}
