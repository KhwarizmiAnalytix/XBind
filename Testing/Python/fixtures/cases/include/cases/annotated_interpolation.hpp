#pragma once
#include "cases/cases_export.h"
#include "cases/interpolator.hpp"

namespace cases {
CASES_EXPOSE inline double annotated_interpolate(double x) { return interpolate(x); }
}
