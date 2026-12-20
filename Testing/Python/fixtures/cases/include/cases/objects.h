// Objects that cross the language boundary: null, const, lending, lifetime
// (M1 to M4, W7, S2 and S4 in docs/design-review-2026-12-12.md).
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "cases/cases_export.h"

namespace cases
{
class CASES_EXPOSE CASES_ONLY("excel") frozen_rate
{
public:
    static std::shared_ptr<const frozen_rate> from_string(const std::string& text)
    {
        return std::shared_ptr<const frozen_rate>(new frozen_rate(std::stod(text)));
    }
    double rate() const { return rate_; }
    double edit() { return rate_; }

private:
    explicit frozen_rate(double rate) : rate_(rate) {}
    double rate_;
};

CASES_EXPOSE CASES_ONLY("excel") inline double edit_rate(std::shared_ptr<frozen_rate> value)
{
    return value->edit();
}

class CASES_EXPOSE curve
{
public:
    curve() = default;
    explicit curve(double rate) : rate_(rate) {}

    double rate() const { return rate_; }
    void   set_rate(double r) { rate_ = r; }
    /// Above the largest signed 64-bit integer.
    std::uint64_t hash() const { return 0xFFFFFFFFFFFFFF00ULL; }

    double spread = 0.0;

private:
    double rate_ = 0.05;
};

CASES_EXPOSE inline double price(std::shared_ptr<const curve> c) { return 100 * c->rate(); }
CASES_EXPOSE inline double price_or_zero(CASES_NULLABLE std::shared_ptr<const curve> c)
{
    return c ? c->rate() : 0.0;
}
CASES_EXPOSE inline bool is_default(std::shared_ptr<curve> c = nullptr) { return c == nullptr; }
CASES_EXPOSE inline double total(const std::vector<std::shared_ptr<const curve>>& curves)
{
    double sum = 0;
    for (const auto& c : curves)
    {
        sum += c->rate();
    }
    return sum;
}

/// Shared by every caller, so nobody may change it.
CASES_EXPOSE inline std::shared_ptr<const curve> official()
{
    static const auto c = std::make_shared<const curve>();
    return c;
}
CASES_EXPOSE inline std::vector<std::shared_ptr<const curve>> officials() { return {official()}; }
CASES_EXPOSE inline void bump(curve& c) { c.set_rate(c.rate() + 1); }
CASES_EXPOSE inline void bump_shared(std::shared_ptr<curve> c) { bump(*c); }

/// Returns its member as const, and as non-const from a non-const object.
class CASES_EXPOSE desk
{
public:
    const curve& view() const { return curve_; }
    curve&       edit() { return curve_; }

    curve own;

private:
    curve curve_;
};
CASES_EXPOSE inline std::shared_ptr<const desk> official_desk()
{
    static const auto d = std::make_shared<const desk>();
    return d;
}

class CASES_EXPOSE inst
{
public:
    virtual ~inst() = default;
    virtual int kind() const { return 1; }
};
class CASES_EXPOSE swap : public inst
{
public:
    int         kind() const override { return 2; }
    std::string ccy = "a currency text longer than the small buffer";
};

class CASES_EXPOSE CASES_EXTENSIBLE pricer
{
public:
    virtual ~pricer()                        = default;
    virtual double price(const inst& i) const = 0;
    double         run() const
    {
        const swap s;
        return price(s);
    }
};
CASES_EXPOSE inline double with_swap(const std::function<double(const inst&)>& f)
{
    const swap s;
    return f(s);
}

class CASES_EXPOSE CASES_EXTENSIBLE fn
{
public:
    virtual ~fn()                     = default;
    virtual double f(double x) const = 0;
};

/// Runs script code on a thread it waits for, in its constructor and in a getter.
class CASES_EXPOSE CASES_THREADSAFE job
{
public:
    explicit job(std::shared_ptr<const fn> f) : f_(std::move(f)) { first_ = run(2.0); }

    CASES_PROPERTY double value() const { return run(first_); }

private:
    double run(double x) const
    {
        double result = 0;
        std::thread([&] { result = f_->f(x); }).join();
        return result;
    }
    std::shared_ptr<const fn> f_;
    double                    first_ = 0;
};

/// Keeps what a script gives it until the process ends, after Python has shut down.
class CASES_EXPOSE settings
{
public:
    static void set_default(std::shared_ptr<const fn> f) { instance() = std::move(f); }
    static void on_change(std::function<void(int)> f) { callback() = std::move(f); }
    static double apply(double x) { return instance() ? instance()->f(x) : x; }

private:
    static std::shared_ptr<const fn>& instance()
    {
        static std::shared_ptr<const fn> value;
        return value;
    }
    static std::function<void(int)>& callback()
    {
        static std::function<void(int)> value;
        return value;
    }
};

/// Stores a reference to its argument.
class CASES_EXPOSE holder
{
public:
    explicit holder(CASES_KEPT curve& c) : curve_(&c) {}
    double rate() const { return curve_->rate(); }
    void   use(CASES_KEPT curve* c) { curve_ = c; }

private:
    curve* curve_;
};
}  // namespace cases
