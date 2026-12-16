#pragma once
#include "demo/demo_export.h"
namespace inv {
class DEMO_EXPOSE calc {
public:
    double f(double x) const;
    double f(int n, double y) const;
};
}
