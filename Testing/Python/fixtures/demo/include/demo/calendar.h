#pragma once

#include <string>

#include "demo/date.h"
#include "demo/demo_export.h"

namespace demo
{
class DEMO_EXPOSE DEMO_EXTENSIBLE holiday_source
{
public:
    virtual ~holiday_source()                    = default;
    virtual bool is_holiday(const date& d) const = 0;
};

class DEMO_EXPOSE DEMO_EXTENSIBLE weekend_rule
{
public:
    virtual ~weekend_rule()                      = default;
    virtual bool is_weekend(const date& d) const = 0;
};

/// Not exposed: its public members are copied into exposed derived classes.
class named_base
{
public:
    std::string label() const { return label_; }

protected:
    std::string label_ = "exchange";
};

#define DEMO_CALENDAR_LABEL "Calendar-{label}-{time}"
/// Multiple inheritance: two exposed interfaces plus an unexposed helper base.
class DEMO_EXPOSE DEMO_EXCEL_HANDLE(DEMO_CALENDAR_LABEL) exchange_calendar : public holiday_source, public weekend_rule, public named_base
{
public:
    exchange_calendar() = default;

    bool is_holiday(const date& d) const override;
    bool is_weekend(const date& d) const override;
    bool is_business_day(const date& d) const { return !is_holiday(d) && !is_weekend(d); }
};

#undef DEMO_CALENDAR_LABEL

/// Takes a base-class reference: any derived object (C++ or script) is accepted.
DEMO_EXPOSE bool check_holiday(const holiday_source& source, const date& d);
}  // namespace demo
