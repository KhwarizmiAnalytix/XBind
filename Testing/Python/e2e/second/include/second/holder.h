// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
//
// A second library that uses the demo's classes: objects cross from one to the other.
#pragma once

#include <algorithm>
#include <atomic>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "demo/shape.h"

// Language-binding annotations, read by XsigmaBind (docs/annotations.md there). They
// expand to nothing unless XsigmaBind parses the headers (__XSIGMA_WRAP__).
#if defined(__XSIGMA_WRAP__) && defined(__clang__)
#define SECOND_EXPOSE __attribute__((annotate("xsigma:expose")))
#define SECOND_HIDE __attribute__((annotate("xsigma:hide")))
#define SECOND_NAME(n) __attribute__((annotate("xsigma:name=" n)))
#define SECOND_EXCEL(n) __attribute__((annotate("xsigma:excel=" n)))
#define SECOND_ONLY(langs) __attribute__((annotate("xsigma:only=" langs)))
#define SECOND_PROPERTY __attribute__((annotate("xsigma:property")))
#define SECOND_THREADSAFE __attribute__((annotate("xsigma:threadsafe")))
#define SECOND_VALUE(kind) __attribute__((annotate("xsigma:value=" #kind)))
#define SECOND_EXTENSIBLE __attribute__((annotate("xsigma:extensible")))
#else
#define SECOND_EXPOSE
#define SECOND_HIDE
#define SECOND_NAME(n)
#define SECOND_EXCEL(n)
#define SECOND_ONLY(langs)
#define SECOND_PROPERTY
#define SECOND_THREADSAFE
#define SECOND_VALUE(kind)
#define SECOND_EXTENSIBLE
#endif

namespace second
{
// Count C++ destruction while a callback closes a wrapper on another thread.
class SECOND_EXPOSE lease_probe final
{
public:
    lease_probe() { ++live_; }
    lease_probe(const lease_probe&) = delete;
    ~lease_probe() { --live_; }
    static int live() { return live_.load(); }
    double run(const std::function<double(double)>& callback) const
    {
        return callback(4.0);
    }
    static int count(const std::vector<std::shared_ptr<lease_probe>>& objects)
    {
        return static_cast<int>(objects.size());
    }
private:
    inline static std::atomic<int> live_{0};
};

class SECOND_EXPOSE holder
{
public:
    void keep(std::shared_ptr<const demo::shape> s) { kept_ = std::move(s); }
    std::shared_ptr<const demo::shape> kept() const { return kept_; }
    double                             area() const { return kept_ ? kept_->area() : 0.0; }

private:
    std::shared_ptr<const demo::shape> kept_;
};

using shape_ptr = std::shared_ptr<const demo::shape>;

/// Objects and collections in both directions of a callback.
class SECOND_EXPOSE SECOND_EXTENSIBLE factory
{
public:
    virtual ~factory() = default;
    /// A shape for each size; none if the size is not supported.
    virtual std::optional<shape_ptr> make(
        const std::vector<double>& sizes, const demo::date& on) const = 0;
    /// The argument is only lent: it must not be used after the call.
    virtual std::string describe(const demo::shape& s) const { return "C++ " + s.name(); }

    /// Calls make() and describe().
    std::string run(const std::vector<double>& sizes) const
    {
        const auto made = make(sizes, demo::date(2026, 12, 25));
        return made ? describe(**made) : "nothing";
    }
};

class SECOND_EXPOSE collections{public : static std::map<std::string, std::vector<double>> scale(
    const std::map<std::string, std::vector<double>>& values, double by){auto out = values;
for (auto& [key, row] : out)
{
    for (auto& x : row)
    {
        x *= by;
    }
}
return out;
}  // namespace second
static std::vector<std::pair<demo::date, double>> reversed(
    std::vector<std::pair<demo::date, double>> fixings)
{
    return {fixings.rbegin(), fixings.rend()};
}
static std::tuple<int, std::string, demo::color_enum> triple(std::optional<int> n)
{
    return {n.value_or(-1), "x", demo::color_enum::GREEN};
}
static double best(
    const std::vector<shape_ptr>& shapes, const std::function<double(const shape_ptr&)>& score)
{
    double out = 0.0;
    for (const auto& s : shapes)
    {
        out = std::max(out, score(s));
    }
    return out;
}
}
;

/// Whether this library's C++ code sees what was registered through the demo's bindings.
SECOND_EXPOSE inline bool sees_shape(const std::string& name)
{
    return demo::shape_registry::is_registered(name);
}

class SECOND_EXPOSE unit_square : public demo::shape
{
public:
    unit_square() = default;
    double      area() const override { return 1.0; }
    std::string name() const override { return "unit square"; }
};
}  // namespace second
