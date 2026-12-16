#pragma once
#include <string_view>
#include <vector>
#include "demo/demo_export.h"
namespace inv {
class DEMO_EXPOSE DEMO_EXTENSIBLE model {
public:
    virtual ~model() = default;
    virtual std::string_view name() const = 0;
    virtual void fill(std::vector<double>& out) const = 0;
    // Fine: the C++ implementation is used.
    DEMO_HIDE virtual void trace(std::vector<double>& out) const;
    virtual double value(double x) const = 0;
};
}
