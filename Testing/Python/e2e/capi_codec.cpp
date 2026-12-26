// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
//
// Round trips of the packed types the demo API does not use.
#include <cstdio>

#include "xsigma_capi_runtime.h"

namespace
{
int failures = 0;

void check(bool ok, const char* what)
{
    if (!ok)
    {
        std::printf("FAILED %s\n", what);
        ++failures;
    }
}

template <typename T> void round_trip(const T& value, const char* what)
{
    uint8_t* data = nullptr;
    int64_t  size = 0;
    xsigma_capi::pack<T>(value, &data, &size);
    check(xsigma_capi::unpack<T>(data, size) == value, what);
    for (int64_t cut = 0; cut < size; ++cut)
    {
        bool refused = false;
        try
        {
            (void)xsigma_capi::unpack<T>(data, cut);
        }
        catch (const std::invalid_argument&)
        {
            refused = true;
        }
        check(refused, what);
    }
    std::free(data);
}
}  // namespace

int main()
{
    using namespace std::string_literals;
    round_trip(std::map<std::string, std::vector<double>>{{"a", {1.5, 2}}, {"b\0c"s, {}}}, "map");
    round_trip(std::unordered_map<int, bool>{{-1, true}, {7, false}}, "unordered_map");
    round_trip(std::tuple<int, std::string, std::optional<float>>{3, "x", 0.5F}, "tuple");
    round_trip(std::pair<uint8_t, std::vector<bool>>{255, {true, false}}, "pair");
    round_trip(std::vector<std::vector<int64_t>>{{1, INT64_MIN}, {}}, "nested vector");
    round_trip(std::vector<std::variant<bool, std::string>>{true, "x"s}, "variant");

    uint8_t* data = nullptr;
    int64_t  size = 0;
    xsigma_capi::pack<int>(300, &data, &size);
    bool refused = false;
    try
    {
        (void)xsigma_capi::unpack<uint8_t>(data, size);
    }
    catch (const std::invalid_argument&)
    {
        refused = true;
    }
    check(refused, "narrowing");
    std::free(data);
    return failures;
}
