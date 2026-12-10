#pragma once

#include <Arduino.h>

namespace SequenceWarning
{
    // WARNING is set by the hub when a neighbouring room is in DANGER
    // (hazard engine neighbour warning, sent as a SetDeviceStatus command)
    void init();
}
