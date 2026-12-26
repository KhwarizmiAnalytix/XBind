#pragma once
#include <string>
#include <string_view>
#include <variant>
#include <vector>
#include "demo/demo_export.h"
namespace inv {
// Errors: a script could only pass the first alternative.
DEMO_EXPOSE void set(const std::variant<double, float>& value);
DEMO_EXPOSE void add(const std::vector<std::variant<std::string, std::string_view>>& names);
// Fine: a result says which one it is.
DEMO_EXPOSE std::variant<double, float> get();
}
