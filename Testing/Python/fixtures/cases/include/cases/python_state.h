// What the Python package adds to the generated module: write-through lists and pickling
// (docs/decisions). Python only, so the other backends do not see these classes.
#pragma once

#include <memory>
#include <string>
#include <stdexcept>
#include <string_view>
#include <utility>
#include <vector>

#include "cases/cases_export.h"

namespace cases
{
/// The two text overloads deliberately use different keyword names.
class CASES_EXPOSE CASES_ONLY("python") CASES_EXTENSIBLE rate_source
{
public:
    virtual ~rate_source() = default;
    virtual int rate() const = 0;

    static void save(std::shared_ptr<const rate_source> source) { saved_ = std::move(source); }
    static void clear() { saved_.reset(); }
    static std::shared_ptr<const rate_source> from_string(const std::string& key)
    {
        return key == "saved" ? saved_ : nullptr;
    }
    CASES_NAME("lookup")
    static std::shared_ptr<const rate_source> from_string(const std::string& text, int index = 0)
    {
        return text == "saved" && index == 0 ? saved_ : nullptr;
    }

protected:
    rate_source() = default;

private:
    inline static std::shared_ptr<const rate_source> saved_;
};

/// A second independent abstract base with a text factory.
class CASES_EXPOSE CASES_ONLY("python") CASES_EXTENSIBLE rate_filter
{
public:
    virtual ~rate_filter() = default;
    virtual bool accepts(int rate) const = 0;
    CASES_NAME("lookup") CASES_THREADSAFE
    static std::shared_ptr<const rate_filter> from_string(const std::string& name)
    {
        throw std::invalid_argument(name);
    }

protected:
    rate_filter() = default;
};

/// A plain struct: default constructible with writable fields, so it is pickled by its fields,
/// and its list property writes itself back.
struct CASES_EXPOSE CASES_ONLY("python") bag
{
    std::vector<int> items_;
    double           scale_ = 1.0;
};

/// The constructor arguments are readable under the same names, so it is pickled by them.
class CASES_EXPOSE CASES_ONLY("python") box
{
public:
    box(int width, int height) : width_(width), height_(height) {}

    CASES_PROPERTY int width() const { return width_; }
    CASES_PROPERTY int height() const { return height_; }

private:
    int width_;
    int height_;
};

/// to_string() and a static from_string(): pickled as its text.
class CASES_EXPOSE CASES_ONLY("python") label
{
public:
    static std::shared_ptr<const label> from_string(std::string_view text)
    {
        auto made   = std::make_shared<label>();
        made->text_ = std::string(text);
        return made;
    }

    /// Empty when the label was not made by from_string().
    const std::string& to_string() const { return text_; }

private:
    std::string text_;
};

/// Field keywords and a factory keyword share the same Python constructor.
struct CASES_EXPOSE CASES_ONLY("python") quote_text
{
    int value_ = 0;

    CASES_NAME("parse")
    static std::shared_ptr<const quote_text> from_string(const std::string& text, int scale = 1)
    {
        return std::make_shared<const quote_text>(quote_text{std::stoi(text) * scale});
    }

    std::string to_string() const { return std::to_string(value_); }
};

/// A list that has a getter and a setter instead of a field.
class CASES_EXPOSE CASES_ONLY("python") playlist
{
public:
    CASES_PROPERTY std::vector<std::string> tracks() const { return tracks_; }
    void                                    set_tracks(std::vector<std::string> value)
    {
        if (value.size() > 3)
        {
            throw std::invalid_argument("a playlist holds at most 3 tracks");
        }
        tracks_ = std::move(value);
    }

private:
    std::vector<std::string> tracks_;
};

/// A list without a setter: Python holds a copy, so the list it returns refuses changes.
class CASES_EXPOSE CASES_ONLY("python") catalog
{
public:
    CASES_PROPERTY std::vector<int> ids() const { return ids_; }

private:
    std::vector<int> ids_{1, 2, 3};
};
}  // namespace cases
