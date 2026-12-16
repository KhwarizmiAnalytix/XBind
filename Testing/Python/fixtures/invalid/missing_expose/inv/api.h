#pragma once
#include "demo/demo_export.h"
namespace inv {
class day_count_context { public: int n_ = 0; };
class DEMO_EXPOSE day_count_fraction {
public:
    double fraction(const day_count_context& context) const;
};
}
