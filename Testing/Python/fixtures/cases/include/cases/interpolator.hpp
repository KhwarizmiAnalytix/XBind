// A third-party header with no binding annotations.
#pragma once
namespace cases {
class interpolator {
public:
    interpolator() = default;
    double evaluate(double x) const { return 2 * x + 1; }
};
inline double interpolate(double x) { return interpolator{}.evaluate(x); }
inline int interpolate(int) { return -1; }
}
