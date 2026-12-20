#pragma once

#include "scalar.h"

#ifdef __XSIGMA_WRAP__
#define AMOUNTS_EXPOSE __attribute__((annotate("xsigma:expose")))
#else
#define AMOUNTS_EXPOSE
#endif

namespace amounts
{
class AMOUNTS_EXPOSE amount
{
public:
    explicit amount(scalar value) : value_(value) {}
    double get() const { return value_; }

private:
    double value_;
};
}  // namespace amounts
