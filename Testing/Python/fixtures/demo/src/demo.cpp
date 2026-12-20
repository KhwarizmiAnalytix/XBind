#include <chrono>
#include <cmath>
#include <map>
#include <mutex>
#include <stdexcept>
#include <thread>

#include "demo/calendar.h"
#include "demo/date.h"
#include "demo/point.h"
#include "demo/shape.h"

namespace demo
{
namespace
{
std::chrono::sys_days to_days(const date& d)
{
    return std::chrono::year_month_day{std::chrono::year{d.year()},
                                       std::chrono::month{static_cast<unsigned>(d.month())},
                                       std::chrono::day{static_cast<unsigned>(d.day())}};
}

date from_days(std::chrono::sys_days s)
{
    const std::chrono::year_month_day ymd{s};
    return {static_cast<int>(ymd.year()), static_cast<int>(static_cast<unsigned>(ymd.month())),
            static_cast<int>(static_cast<unsigned>(ymd.day()))};
}

struct registry_state
{
    std::mutex                              mutex_;
    std::map<std::string, ptr_const<shape>> items_;
};

registry_state& state()
{
    static registry_state s;
    return s;
}
}  // namespace

int date::weekday() const noexcept
{
    return static_cast<int>(std::chrono::weekday{to_days(*this)}.iso_encoding()) - 1;
}

date date::add_days(int n) const
{
    return from_days(to_days(*this) + std::chrono::days{n});
}

tenor tenor::from_string(std::string_view text)
{
    if (text.size() < 2)
        throw std::invalid_argument("bad tenor: " + std::string(text));
    const char unit = text.back();
    if (unit != 'D' && unit != 'W' && unit != 'M' && unit != 'Y')
        throw std::invalid_argument("bad tenor unit: " + std::string(text));
    return {std::stoi(std::string(text.substr(0, text.size() - 1))), unit};
}

std::string tenor::to_string() const
{
    return std::to_string(n_) + unit_;
}

circle::circle(double radius, color_enum c) : shape(c), radius_(radius) {}

ptr_const<circle> circle::from_string(std::string_view text, color_enum c)
{
    std::size_t  used = 0;
    const double r    = std::stod(std::string(text), &used);
    if (used != text.size())
    {
        throw std::invalid_argument("not a radius: " + std::string(text));
    }
    return std::make_shared<const circle>(r, c);
}

double circle::area() const
{
    return 3.14159265358979323846 * radius_ * radius_;
}

void shape_registry::register_shape(const std::string& key, ptr_const<shape> value)
{
    if (!value)
        throw std::invalid_argument("null shape");
    const std::lock_guard<std::mutex> lock(state().mutex_);
    state().items_[key] = std::move(value);
}

void shape_registry::unregister_shape(const std::string& key)
{
    const std::lock_guard<std::mutex> lock(state().mutex_);
    state().items_.erase(key);
}

bool shape_registry::is_registered(const std::string& key)
{
    const std::lock_guard<std::mutex> lock(state().mutex_);
    return state().items_.count(key) != 0;
}

ptr_const<shape> shape::from_string(const std::string& key)
{
    return shape_registry::from_string(key);
}

ptr_const<shape> shape_registry::from_string(const std::string& key)
{
    const std::lock_guard<std::mutex> lock(state().mutex_);
    auto                              it = state().items_.find(key);
    if (it == state().items_.end())
        throw std::out_of_range("no shape registered as " + key);
    return it->second;
}

std::vector<std::string> shape_registry::names()
{
    const std::lock_guard<std::mutex> lock(state().mutex_);
    std::vector<std::string>          out;
    for (const auto& kv : state().items_)
        out.push_back(kv.first);
    return out;
}

double shape_registry::total_area()
{
    std::vector<ptr_const<shape>> copy;
    {
        // Never call back into scripts while holding the lock.
        const std::lock_guard<std::mutex> lock(state().mutex_);
        for (const auto& kv : state().items_)
            copy.push_back(kv.second);
    }
    return demo::total_area(copy);
}

double shape_registry::total_area_parallel(int threads)
{
    std::vector<ptr_const<shape>> copy;
    {
        const std::lock_guard<std::mutex> lock(state().mutex_);
        for (const auto& kv : state().items_)
            copy.push_back(kv.second);
    }
    std::vector<double>      partial(static_cast<std::size_t>(threads), 0.0);
    std::vector<std::thread> pool;
    for (int t = 0; t < threads; ++t)
        pool.emplace_back([&, t] {
            for (std::size_t i = static_cast<std::size_t>(t); i < copy.size();
                 i += static_cast<std::size_t>(threads))
                partial[static_cast<std::size_t>(t)] += copy[i]->area();
        });
    for (auto& th : pool)
        th.join();
    double sum = 0.0;
    for (double p : partial)
        sum += p;
    return sum;
}

double total_area(const std::vector<ptr_const<shape>>& shapes)
{
    double sum = 0.0;
    for (const auto& s : shapes)
        sum += s->area();
    return sum;
}

double apply_twice(const std::function<double(double)>& f, double x)
{
    return f(f(x));
}

std::optional<date> next_weekday(const date& d, std::optional<int> lag)
{
    if (d.invalid())
        return std::nullopt;
    date next = d.add_days(1);
    while (next.weekday() >= 5)
        next = next.add_days(1);
    return lag ? next.add_days(*lag) : next;
}

tenor double_tenor(const tenor& t)
{
    return {t.n() * 2, t.unit()};
}

bool exchange_calendar::is_holiday(const date& d) const
{
    return d.month() == 12 && d.day() == 25;
}

bool exchange_calendar::is_weekend(const date& d) const
{
    return d.weekday() >= 5;
}

bool check_holiday(const holiday_source& source, const date& d)
{
    return source.is_holiday(d);
}

std::string point::to_string() const
{
    return "(" + std::to_string(x_) + ", " + std::to_string(y_) + ")";
}

double point::norm() const
{
    return std::sqrt(x_ * x_ + y_ * y_);
}

double point::norm(double p) const
{
    return std::pow(std::pow(std::abs(x_), p) + std::pow(std::abs(y_), p), 1.0 / p);
}
}  // namespace demo
