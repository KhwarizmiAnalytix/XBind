// What makes up a class: using declarations, special members, unusual fields
// (W1 to W3, W6, B1, B4 to B6 and S1 in docs/design-review-2026-12-12.md).
#pragma once

#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <span>
#include <stdexcept>
#include <string>
#include <vector>

#include "cases/cases_export.h"

namespace cases
{
class CASES_EXPOSE first
{
public:
    std::string source() const { return "first"; }
};
class CASES_EXPOSE second
{
public:
    std::string source() const { return "second"; }
};
class CASES_EXPOSE both : public first, public second
{
public:
    using second::source;
};

class CASES_EXPOSE scale
{
public:
    double times(double x) const { return 2 * x; }
    double times(double x, double y) const { return 2 * x * y; }
};
class CASES_EXPOSE text_scale : public scale
{
public:
    using scale::times;
    CASES_EXCEL("CASES.TEXT_SCALE.TIMES_TEXT")
    std::string times(const std::string& s) const { return s + s; }
    double      times(double x) const { return 3 * x; }
};

/// Not exposed, and not a public base.
class impl
{
public:
    int         level() const { return level_; }
    void        raise(int by) { level_ += by; }
    static int  limit() { return 10; }
    std::string tag = "impl";

protected:
    int level_ = 1;
};
class CASES_EXPOSE facade : impl
{
public:
    using impl::level;
    using impl::limit;
    using impl::raise;
    using impl::tag;
};

/// Two levels of unexposed bases, with an overloaded method.
class lower
{
public:
    int deep() const { return 7; }
    int deep(int x) const { return 7 * x; }
};
class middle : public lower
{
public:
    virtual ~middle() = default;
    int shallow() const { return 3; }
};
/// Its virtual destructor is inherited from a base that is not exposed.
class CASES_EXPOSE CASES_EXTENSIBLE leaf : public middle
{
public:
    virtual int twice(int x) const { return 2 * x; }
};

class CASES_EXPOSE named
{
public:
    explicit named(std::string name) : name_(std::move(name)) {}
    named(std::string name, int n) : name_(name + std::to_string(n)) {}
    std::string name() const { return name_; }

private:
    std::string name_;
};
/// Only constructors of the base, none of its own and no default constructor.
class CASES_EXPOSE renamed : public named
{
public:
    using named::named;
};

/// Implicitly deleted default constructor and assignment, reference and bit-field.
class CASES_EXPOSE odd_fields
{
public:
    explicit odd_fields(int low) : low_bits(low), shared(counter()) {}

    int         low_bits : 4;
    int&        shared;
    const int   fixed = 5;
    std::string text;

    std::string lvalue_only() const& { return text; }

private:
    static int& counter()
    {
        static int value = 0;
        return value;
    }
};

class CASES_EXPOSE engine
{
public:
    engine()              = default;
    engine(const engine&) = delete;
    int power             = 100;
};
class CASES_EXPOSE car
{
public:
    engine motor;

private:
    std::vector<std::unique_ptr<int>> parts_;
};

/// The protected pure virtual method is in a base that scripts do not extend.
class CASES_EXPOSE step
{
public:
    virtual ~step() = default;
    double run(double x) const { return do_run(x); }

protected:
    virtual double do_run(double x) const = 0;
};
class CASES_EXPOSE CASES_EXTENSIBLE named_step : public step
{
public:
    virtual std::string label() const { return "step"; }
};

/// A virtual method that scripts see as a property.
class CASES_EXPOSE CASES_EXTENSIBLE quote
{
public:
    virtual ~quote() = default;
    CASES_PROPERTY virtual double mid() const { return mid_; }
    virtual void set_mid(double m) { mid_ = m; }
    double       doubled() const { return 2 * mid(); }
    void         assign(double m) { set_mid(m); }

private:
    double mid_ = 1.5;
};

CASES_EXPOSE inline double sum(std::span<const double> values)
{
    double total = 0;
    for (const double v : values)
    {
        total += v;
    }
    return total;
}
CASES_EXPOSE inline std::span<const double> constants()
{
    static const std::vector<double> values{1.0, 2.5};
    return values;
}

class CASES_EXPOSE options
{
public:
    int uses = 0;
};
/// The default is a new object for each call.
CASES_EXPOSE inline int uses(int step = 1, std::shared_ptr<options> o = std::make_shared<options>())
{
    o->uses += step;
    return o->uses;
}

/// The library's own exceptions.
class CASES_EXPOSE library_error : public std::runtime_error
{
public:
    using std::runtime_error::runtime_error;
};
class CASES_EXPOSE CASES_NAME("bad_quote") bad_quote_error : public library_error
{
public:
    using library_error::library_error;
};
CASES_EXPOSE inline void fail(const std::string& kind)
{
    if (kind == "library")
    {
        throw library_error("library");
    }
    if (kind == "quote")
    {
        throw bad_quote_error("quote");
    }
    if (kind == "overflow")
    {
        throw std::overflow_error("overflow");
    }
    if (kind == "range")
    {
        throw std::range_error("range");
    }
    if (kind == "index")
    {
        throw std::out_of_range("index");
    }
    if (kind == "logic")
    {
        throw std::logic_error("logic");
    }
    throw std::invalid_argument("argument");
}
}  // namespace cases

// The same names in two namespaces: one of each is renamed.
namespace rates
{
CASES_EXPOSE CASES_NAME("rates_price") inline double price(double x) { return x + 1; }
}  // namespace rates
