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
