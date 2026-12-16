#pragma once
#include "demo/demo_export.h"
namespace inv {
class DEMO_EXPOSE DEMO_VALUE(ymd) timestamp {
public:
    timestamp() = default;
    timestamp(int y, int m, int d);
    int year() const;
    int month() const;
    int day() const;
    int hour() const;
};
}
