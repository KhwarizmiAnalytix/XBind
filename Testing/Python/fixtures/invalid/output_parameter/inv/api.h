#pragma once
#include <map>
#include <span>
#include <string>
#include <vector>
#include "demo/demo_export.h"
namespace inv {
// Errors: a script would not get what C++ writes through these.
DEMO_EXPOSE void solve(const std::vector<double>& b, std::vector<double>& x);
DEMO_EXPOSE void sort(std::span<double> values);
class DEMO_EXPOSE reader {
public:
    bool next(int& value);
    // Fine: the caller's object is changed, or nothing is.
    void read_into(reader& other);
    double sum(std::span<const double> values) const;
};
}
