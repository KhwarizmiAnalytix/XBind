#pragma once

#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "demo/date.h"
#include "demo/demo_export.h"

namespace demo
{
enum class DEMO_EXPOSE color_enum : int
{
    RED   = 0,  ///< Red.
    GREEN = 1,  ///< Green.
    BLUE  = 2,  ///< Blue.
};

/**
 * @brief A 2-D shape.
 *
 * Scripts may implement it (EXTENSIBLE) and register the result by name.
 */
class DEMO_EXPOSE DEMO_EXTENSIBLE shape
{
public:
    virtual ~shape() = default;

    /// The shape registered as @p key (shape_registry), which may be one a script wrote.
    /// @throws std::out_of_range when nothing is registered as @p key.
    DEMO_ONLY("python") static ptr_const<shape> from_string(const std::string& key);

    /// Area of the shape.
    virtual double area() const = 0;
    /// Human-readable name.
    virtual std::string name() const { return "shape"; }
    /// Number of sides (0 for curves).
    virtual int sides() const noexcept { return 0; }

    /**
     * @brief Area multiplied by a factor; calls the virtual area() from C++.
     * @param factor Scale factor.
     */
    double scaled_area(double factor = 2.0) const { return area() * factor; }

    DEMO_PROPERTY color_enum color() const noexcept { return color_; }
    void                     set_color(color_enum c) noexcept { color_ = c; }

protected:
    shape() = default;
    explicit shape(color_enum c) : color_(c) {}

private:
    color_enum color_ = color_enum::RED;
};

class DEMO_EXPOSE circle final : public shape
{
public:
    explicit circle(double radius = 1.0, color_enum c = color_enum::BLUE);

    /// Reads a radius such as "2.5".
    /// @throws std::invalid_argument when @p text is not a number.
    static ptr_const<circle> from_string(
        std::string_view text, color_enum c = color_enum::BLUE);

    double      area() const override;
    std::string name() const override { return "circle"; }
    double      radius() const noexcept { return radius_; }
    bool        operator==(const circle& other) const noexcept { return radius_ == other.radius_; }

    DEMO_HIDE void internal_only() {}

private:
    double radius_;
};

/// Shapes registered by name, so C++ code can find implementations written in scripts.
class DEMO_EXPOSE shape_registry
{
public:
    static void                     register_shape(const std::string& key, ptr_const<shape> value);
    static void                     unregister_shape(const std::string& key);
    static bool                     is_registered(const std::string& key);
    static ptr_const<shape>         from_string(const std::string& key);
    static std::vector<std::string> names();
    /// Sum of the areas of every registered shape (calls into scripts).
    static double total_area();
    /// Same sum, computed on @p threads C++ worker threads (THREADSAFE: no GIL held).
    DEMO_THREADSAFE static double total_area_parallel(int threads);
};

/// Sum of the areas of @p shapes.
DEMO_EXPOSE double total_area(const std::vector<ptr_const<shape>>& shapes);
/// f(f(x)): exercises std::function callbacks from scripts.
DEMO_EXPOSE double apply_twice(const std::function<double(double)>& f, double x);
/// The next weekday after @p d, shifted by @p lag extra days when given.
DEMO_EXPOSE std::optional<date> next_weekday(const date& d, std::optional<int> lag = std::nullopt);
/// Doubles the count of a tenor ("3M" -> "6M").
DEMO_EXPOSE tenor double_tenor(const tenor& t);
}  // namespace demo
