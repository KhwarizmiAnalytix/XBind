// Class templates (B1, B2 and W9 in docs/design-review-2026-12-12.md).
#pragma once

#include <cstddef>
#include <stdexcept>
#include <string>
#include <vector>

#include "cases/cases_export.h"

namespace cases
{
template <typename T>
class storage
{
public:
    using value_type = T;
    using size_type  = std::size_t;

    size_type size() const { return data_.size(); }
    void      fill(const value_type& value) { data_.assign(data_.size(), value); }

protected:
    explicit storage(size_type n) : data_(n) {}
    std::vector<T> data_;
};

/// Dense matrix.
template <typename T, int Block = 4>
class matrix final : public storage<T>
{
public:
    using typename storage<T>::size_type;
    using typename storage<T>::value_type;
    using reference = value_type&;
    enum class order
    {
        ROWS    = 1,
        COLUMNS = 2
    };

    matrix(size_type rows, size_type columns, value_type value = value_type{})
        : storage<T>(rows * columns), columns_(columns)
    {
        this->fill(value);
    }

    size_type  rows() const { return this->size() / columns_; }
    value_type at(size_type row, size_type column) const { return this->data_.at(row * columns_ + column); }
    void       set(size_type row, size_type column, const value_type& value)
    {
        this->data_.at(row * columns_ + column) = value;
    }
    order  layout() const { return order::ROWS; }
    matrix operator+(const matrix& other) const
    {
        matrix out(*this);
        for (size_type i = 0; i < this->size(); ++i)
        {
            out.data_[i] += other.data_.at(i);
        }
        return out;
    }
    static int block() { return Block; }
    /// Only for some arguments.
    value_type trace() const
        requires(Block > 100)
    {
        return value_type{};
    }

private:
    size_type columns_;
};

/// A specialization with members of its own.
template <>
class matrix<bool, 4>
{
public:
    std::string describe() const { return "bits"; }
};

using matrix_d CASES_EXPOSE  = matrix<double>;
using matrix_8 CASES_EXPOSE  = matrix<float, 8>;
using bit_matrix CASES_EXPOSE = matrix<bool>;

/// An ordinary class whose base is a template.
class CASES_EXPOSE samples : public storage<double>
{
public:
    explicit samples(std::size_t n) : storage<double>(n) {}
};
}  // namespace cases
