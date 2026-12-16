#pragma once

#include <string>
#include <string_view>

#include "demo/demo_export.h"

namespace demo
{
/// Calendar date; crosses into Python as datetime.date (VALUE ymd).
class DEMO_EXPOSE DEMO_VALUE(ymd) date
{
public:
    /// Invalid date (maps to None).
    date() = default;
    date(int y, int m, int d) : y_(y), m_(m), d_(d) {}

    bool invalid() const noexcept { return y_ == 0; }
    int  year() const noexcept { return y_; }
    int  month() const noexcept { return m_; }
    int  day() const noexcept { return d_; }
    /// 0 = Monday ... 6 = Sunday.
    int weekday() const noexcept;
    date add_days(int n) const;

private:
    int y_ = 0;
    int m_ = 0;
    int d_ = 0;
};

/// Period such as "3M"; crosses into Python as str (VALUE string).
class DEMO_EXPOSE DEMO_VALUE(string) tenor
{
public:
    tenor() = default;
    tenor(int n, char unit) : n_(n), unit_(unit) {}

    /// @throws std::invalid_argument on malformed text.
    static tenor from_string(std::string_view text);
    std::string  to_string() const;
    int          n() const noexcept { return n_; }
    char         unit() const noexcept { return unit_; }

private:
    int  n_    = 0;
    char unit_ = 'D';
};
}  // namespace demo
