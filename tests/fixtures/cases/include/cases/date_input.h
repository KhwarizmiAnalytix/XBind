// A date type with native serial and text conversions for January 1900.
#pragma once

#include <stdexcept>
#include <string_view>

#include "cases/cases_export.h"

namespace cases
{
class CASES_EXPOSE CASES_VALUE(ymd) event_date
{
public:
    event_date() = default;
    event_date(int y, int m, int d) : year_(y), month_(m), day_(d) {}
    explicit event_date(double serial)
    {
        if (!(serial >= 1 && serial < 32))
            throw std::invalid_argument("expected January 1900");
        day_      = static_cast<int>(serial);
        fraction_ = serial - day_;
    }

    static event_date from_string(std::string_view text)
    {
        if (text != "01Jan1900")
            throw std::runtime_error("invalid event date");
        return event_date(1900, 1, 1);
    }

    int    year() const { return year_; }
    int    month() const { return month_; }
    int    day() const { return day_; }
    double fraction() const { return fraction_; }

private:
    int    year_     = 1900;
    int    month_    = 1;
    int    day_      = 1;
    double fraction_ = 0;
};

CASES_EXPOSE inline double event_day(const event_date& d)
{
    return d.day() + d.fraction();
}
}  // namespace cases
