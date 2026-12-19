// Class templates (B1, B2 and W9 in docs/design-review-2026-12-12.md).
#pragma once

#include <algorithm>
#include <cstddef>
#include <memory>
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
    void      fill(const value_type& value) { std::fill(data_.begin(), data_.end(), value); }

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
    enum class order : int
    {
        ROWS    = 1,
        COLUMNS = 2
    };

    matrix(size_type rows, size_type columns, value_type value = value_type{})
        : storage<T>(rows * columns), rows_(rows), columns_(columns)
    {
        this->fill(value);
    }

    size_type  rows() const { return rows_; }
    CASES_HIDE size_type columns() const { return columns_; }
    CASES_HIDE value_type* data() { return this->data_.data(); }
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
    size_type rows_;
    size_type columns_;
};

/// A specialization with members of its own.
template <>
class matrix<bool, 4>
{
public:
    std::string describe() const { return "bits"; }
};

using matrix_d CASES_EXPOSE CASES_BUFFER(row_major) = matrix<double>;
using matrix_8 CASES_EXPOSE CASES_BUFFER(row_major) = matrix<float, 8>;
using bit_matrix CASES_EXPOSE = matrix<bool>;

CASES_EXPOSE CASES_ONLY("python") inline std::shared_ptr<const matrix_d> frozen_matrix()
{
    return std::make_shared<matrix_d>(2, 3, 7.0);
}

class CASES_EXPOSE CASES_ONLY("python") CASES_BUFFER(column_major) columns_view
{
public:
    columns_view() = default;
    CASES_HIDE std::size_t rows() const { return 2; }
    CASES_HIDE std::size_t columns() const { return 3; }
    CASES_HIDE std::size_t size() const { return 6; }
    CASES_HIDE const int* data() const { return values_; }

private:
    int values_[6] = {1, 2, 3, 4, 5, 6};
};

/// An ordinary class whose base is a template.
class CASES_EXPOSE samples : public storage<double>
{
public:
    explicit samples(std::size_t n) : storage<double>(n) {}
};
}  // namespace cases
