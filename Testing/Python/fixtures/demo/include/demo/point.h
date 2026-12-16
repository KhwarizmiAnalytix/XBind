#pragma once

#include <cstddef>
#include <string>
#include <vector>

#include "demo/demo_export.h"

namespace demo
{
/// A point in the plane: overloads, operators, fields and static methods.
struct DEMO_EXPOSE point
{
    double x_ = 0.0;
    double y_ = 0.0;

    point() = default;
    point(double x, double y) : x_(x), y_(y) {}

    point       operator+(const point& o) const { return {x_ + o.x_, y_ + o.y_}; }
    point       operator-() const { return {-x_, -y_}; }
    bool        operator==(const point&) const = default;
    std::string to_string() const;

    DEMO_EXCEL("DEMO.POINT.NORM") double norm() const;
    DEMO_EXCEL("DEMO.POINT.NORMP") double norm(double p) const;
    static point                          origin() { return {}; }
};

/// Template exposed through an annotated alias.
template <typename T>
class small_vector
{
public:
    small_vector() = default;
    explicit small_vector(std::size_t n, T value = T{}) : data_(n, value) {}

    std::size_t size() const noexcept { return data_.size(); }
    T           get(std::size_t i) const { return data_.at(i); }
    void        set(std::size_t i, T value) { data_.at(i) = value; }
    T           sum() const
    {
        T s{};
        for (const T& v : data_)
            s += v;
        return s;
    }

private:
    std::vector<T> data_;
};

using vector_d DEMO_EXPOSE = small_vector<double>;
}  // namespace demo
