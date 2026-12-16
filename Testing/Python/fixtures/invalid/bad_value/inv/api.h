#pragma once
#include "demo/demo_export.h"
namespace inv {
class DEMO_EXPOSE DEMO_VALUE(ymd) partial_date {
public:
    partial_date() = default;
    partial_date(int y, int m, int d);
    int year() const;
    int month() const;
};
class DEMO_EXPOSE DEMO_VALUE(money) cash { public: cash() = default; };
}
