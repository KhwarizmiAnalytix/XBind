// Parameters and results of one of several types.
#pragma once

#include <memory>
#include <stdexcept>
#include <string>
#include <variant>
#include <vector>

#include "cases/cases_export.h"
#include "cases/date_input.h"
#include "cases/objects.h"

namespace cases
{
/// A number of years, written "5Y".
class CASES_EXPOSE CASES_VALUE(string) period
{
public:
    period() = default;
    static period from_string(const std::string& text)
    {
        if (text.size() != 2 || text[1] != 'Y')
            throw std::invalid_argument("invalid period " + text);
        period out;
        out.years_ = text[0] - '0';
        return out;
    }
    std::string to_string() const { return std::to_string(years_) + "Y"; }
    int         years() const { return years_; }

private:
    int years_ = 0;
};

/// A value and its later changes.
class CASES_EXPOSE ladder
{
public:
    double              first = 0;
    std::vector<double> later;
};

/// The day of a date, or 100 for each year.
/// @param when a day of January 1900, or a period.
CASES_EXPOSE inline double days(const std::variant<event_date, period>& when)
{
    const auto* date = std::get_if<event_date>(&when);
    return date != nullptr ? event_day(*date) : 100.0 * std::get<period>(when).years();
}
CASES_EXPOSE inline double last(std::variant<double, ladder> amount)
{
    const auto* steps = std::get_if<ladder>(&amount);
    return steps == nullptr ? std::get<double>(amount)
                            : (steps->later.empty() ? steps->first : steps->later.back());
}
CASES_EXPOSE inline double rate_of(const std::variant<double, std::shared_ptr<const curve>>& x)
{
    const auto* c = std::get_if<std::shared_ptr<const curve>>(&x);
    return c == nullptr ? std::get<double>(x) : (*c)->rate();
}
/// The number in each text, or the text itself.
CASES_EXPOSE inline std::vector<std::variant<double, std::string>> read_all(
    const std::vector<std::string>& texts)
{
    std::vector<std::variant<double, std::string>> out;
    for (const auto& text : texts)
    {
        const bool number = text.find_first_not_of("0123456789.") == std::string::npos;
        out.push_back(number ? std::variant<double, std::string>(std::stod(text)) : text);
    }
    return out;
}
/// One number, or many.
CASES_EXPOSE inline std::variant<double, std::vector<double>> twice(
    std::variant<double, std::vector<double>> x)
{
    if (auto* one = std::get_if<double>(&x))
        *one *= 2;
    else
        for (double& item : std::get<std::vector<double>>(x))
            item *= 2;
    return x;
}
}  // namespace cases
