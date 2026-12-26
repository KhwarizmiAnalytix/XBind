// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
//
// Excel side of a generated add-in: cells, conversions, handles and registration.
// Included by the generated source only.
#pragma once

#include <array>
#include <cmath>
#include <initializer_list>
#include <variant>

#include "xsigma_capi_runtime.h"

// Excel calls an add-in, and is called back, with the __stdcall convention. Only 32-bit x86
// tells it apart: there the compiler also decorates the name (_name@bytes), and Excel looks
// a function up by its plain name, so XSIGMA_XLL_NAME exports it under that one.
#if defined(_WIN32)
#define XSIGMA_XLL_CALL __stdcall
#else  // other systems only build the add-in to test it
#define XSIGMA_XLL_CALL
#endif

#if defined(_WIN32) && defined(_M_IX86)
#define XSIGMA_XLL_EXPORT extern "C"
#define XSIGMA_XLL_NAME(name, bytes)                                                               \
    __pragma(comment(linker, "/EXPORT:" #name "=_" #name "@" #bytes))
#elif defined(_WIN32)
#define XSIGMA_XLL_EXPORT extern "C" __declspec(dllexport)
#define XSIGMA_XLL_NAME(name, bytes)
#else
#define XSIGMA_XLL_EXPORT extern "C" __attribute__((visibility("default")))
#define XSIGMA_XLL_NAME(name, bytes)
#endif

namespace xsigma_xll
{
//---------------------------------------------------------------------- Excel's C interface
// The binary layout of XLOPER12 and the numbers below are Excel's documented C API. They are
// written out here so that building an add-in does not need the Excel SDK.
struct cell
{
    struct area
    {
        int32_t row_first, row_last, column_first, column_last;
    };
    union
    {
        double          number;
        const char16_t* text;  // the first character is the length
        int32_t         boolean;
        int32_t         error;
        int32_t         integer;
        struct
        {
            const cell* cells;
            int32_t     rows, columns;
        } array;
        struct
        {
            uint16_t count;
            area     at;
        } here;  // a range on the current sheet
        struct
        {
            const void* areas;
            uintptr_t   sheet;
        } there;  // a range on any sheet
        struct
        {
            uint64_t a;
            int32_t  b, c;
            uint8_t  d;
        } flow;  // gives the union its size
    };
    uint32_t type;
};
static_assert(sizeof(cell) == 32, "cell must have the layout of XLOPER12");

enum : uint32_t
{
    NUMBER        = 0x1,
    TEXT          = 0x2,
    BOOLEAN       = 0x4,
    THERE         = 0x8,
    ERROR_VALUE   = 0x10,
    ARRAY         = 0x40,
    MISSING       = 0x80,
    EMPTY         = 0x100,
    HERE          = 0x400,
    INTEGER       = 0x800,
    TYPE_BITS     = 0xFFF,
    FREE_BY_EXCEL = 0x1000,
    FREE_BY_ADDIN = 0x4000
};
enum : int32_t
{
    ERROR_VALUE_CODE = 15,
    ERROR_NA         = 42
};
enum : int
{
    FREE       = 0x4000,
    SHEET_NAME = 0x4005,
    ADDIN_NAME = 0x4009,
    CALLER     = 89,
    REGISTER   = 149
};

using excel_function = int(XSIGMA_XLL_CALL*)(
    int function, int count, cell** arguments, cell* result);

// Calls Excel; throws if it refuses. Defined in xsigma_xll.cpp, like everything not a template.
void call_excel(int function, cell* result, std::initializer_list<cell*> arguments);

//---------------------------------------------------------------------- what a function returns
struct nothing
{
};  // shown as #N/A
using output = std::variant<nothing, double, bool, std::string>;
using row    = std::vector<output>;

struct table
{
    std::vector<row> rows;
};

// An error value found in an argument: passed on as the result, as Excel's own functions do.
struct error_in_cell
{
    int32_t code;
};

// Runs the body of a function: converts its result, and any exception to #VALUE!.
cell* finish(const char* name, const std::function<table()>& body);

//---------------------------------------------------------------------- arguments
struct view
{
    const cell* first;
    int         rows, columns, stride;

    const cell& at(int r, int c) const
    {
        return first[static_cast<std::ptrdiff_t>(r) * stride + c];
    }
    view        part(int r, int c) const { return {&at(r, c), 1, columns - c, stride}; }
    int         size() const { return rows * columns; }
    const cell& operator[](int i) const { return at(i / columns, i % columns); }
};

view        look(const cell* argument);  // an array, or a single cell
bool        blank(const cell& c);
double      to_number(const cell& c);
bool        to_bool(const cell& c);
std::string to_text(const cell& c);
int         to_date(const cell& c);  // Excel's day number -> yyyymmdd
double      from_date(int yyyymmdd);
bool        same_word(const std::string& a, const char* b);

bool unset(const cell* argument);  // left out, or an empty cell

// How many arguments to pass to C++: the smallest allowed number that covers all those given.
int count(std::initializer_list<const cell*> arguments, std::initializer_list<int> allowed);

//---------------------------------------------------------------------- objects in cells
// An object is shown as text such as "circle:k3x9q0-7": its class, a word that is different in
// every session (a saved workbook still shows the old texts), and a number. It belongs to the
// cell that made it. When that cell is calculated again the object is dropped, but only after
// many others: cells are known by position, so the old text may just have moved to another cell.
std::string                    handle_label(const xsigma_object* object);
std::string                    handle_time();
std::string                    default_label(const xsigma_object* object);
std::string                    keep(xsigma_object* object);
std::shared_ptr<xsigma_object> find(const cell& c);

// Specialized by the generated source for a class that can also be given as text where an object
// is expected: make() is its from_string. A tenor is written "3M" in the cell, with no other cell
// to make it first. Live handles take priority over literal input, even without a colon.
template <typename T> struct text_object
{
    static constexpr bool available = false;
};

bool makes_object(const cell& c);

template <typename T> auto made_from_text(const cell& c)
{
    auto made = text_object<std::remove_const_t<T>>::make(to_text(c));
    xsigma_capi::require(made != nullptr, "the text does not make an object");
    return made;
}

//---------------------------------------------------------------------- conversions
// rank 0: one cell; 1: a row or column; 2: a table. VALUE classes, enums and exposed classes
// are added by the generated source.
template <typename T, typename = void> struct convert;

template <typename E>
struct names;  // static constexpr std::array<std::pair<const char*, E>, N> all;

inline void one_value(const view& v)
{
    xsigma_capi::require(v.size() == 1, "expected one cell, got a range");
    xsigma_capi::require(!blank(v[0]), "a value is missing");
}

template <> struct convert<bool>
{
    static constexpr int rank = 0;
    static bool          read(const view& v)
    {
        one_value(v);
        return to_bool(v[0]);
    }
    static output write(bool v) { return v; }
};
template <typename T>
struct convert<T, std::enable_if_t<std::is_integral_v<T> && !std::is_same_v<T, bool>>>
{
    static constexpr int rank = 0;
    static T             read(const view& v)
    {
        one_value(v);
        const double x = to_number(v[0]);
        xsigma_capi::require(
            x == std::floor(x) && std::abs(x) <= 9007199254740992.0, "expected a whole number");
        return xsigma_capi::narrow<T>(static_cast<int64_t>(x));
    }
    static output write(T v) { return static_cast<double>(v); }
};
template <typename T> struct convert<T, std::enable_if_t<std::is_floating_point_v<T>>>
{
    static constexpr int rank = 0;
    static T             read(const view& v)
    {
        one_value(v);
        return static_cast<T>(to_number(v[0]));
    }
    static output write(T v)
    {
        if (!std::isfinite(v))
        {
            return nothing{};
        }  // Excel has no NaN or infinity
        return static_cast<double>(v);
    }
};
template <typename T> struct convert<T, std::enable_if_t<std::is_enum_v<T>>>
{
    static constexpr int rank = 0;
    static T             read(const view& v)
    {
        one_value(v);
        const bool        number = (v[0].type & TYPE_BITS) != TEXT;
        const std::string text   = number ? std::string() : to_text(v[0]);
        std::string       known;
        for (const auto& [name, value] : names<T>::all)
        {
            if (number ? to_number(v[0]) == static_cast<double>(value) : same_word(text, name))
            {
                return value;
            }
            known += known.empty() ? "" : ", ";
            known += name;
        }
        throw std::invalid_argument("expected one of " + known);
    }
    static output write(T v)
    {
        for (const auto& [name, value] : names<T>::all)
        {
            if (value == v)
            {
                return std::string(name);
            }
        }
        return static_cast<double>(v);
    }
};
template <> struct convert<std::string>
{
    static constexpr int rank = 0;
    static std::string   read(const view& v)
    {
        one_value(v);
        return to_text(v[0]);
    }
    static output write(std::string_view v) { return std::string(v); }
};
template <typename T> struct convert<std::shared_ptr<T>>
{
    static constexpr int      rank = 0;
    static std::shared_ptr<T> read(const view& v)
    {
        one_value(v);
        if constexpr (text_object<std::remove_const_t<T>>::available)
        {
            if (makes_object(v[0]))
            {
                auto made = made_from_text<T>(v[0]);
                if constexpr (std::is_convertible_v<decltype(made), std::shared_ptr<T>>)
                {
                    return made;
                }
                else
                {
                    throw std::invalid_argument("this object is read-only: C++ returned it as const");
                }
            }
        }
        return xsigma_capi::share<T>(find(v[0]).get());
    }
    static output write(const std::shared_ptr<T>& v)
    {
        if (v == nullptr)
        {
            return nothing{};
        }
        return keep(xsigma_capi::wrap(v));
    }
};
template <typename T> struct convert<T, std::enable_if_t<xsigma_capi::is_exposed<T>::value>>
{
    static constexpr int rank = 0;
    static T             read(const view& v) { return *convert<std::shared_ptr<const T>>::read(v); }
    static output        write(const T& v)
    {
        return convert<std::shared_ptr<T>>::write(std::make_shared<T>(v));
    }
};
template <typename T> struct convert<std::optional<T>>
{
    static constexpr int    rank = convert<T>::rank;
    static std::optional<T> read(const view& v)
    {
        if (v.size() == 1 && blank(v[0]))
        {
            return std::nullopt;
        }
        return convert<T>::read(v);
    }
    static auto write(const std::optional<T>& v) -> decltype(convert<T>::write(*v))
    {
        if (v.has_value())
        {
            return convert<T>::write(*v);
        }
        if constexpr (rank == 0)
        {
            return nothing{};
        }
        else
        {
            return {};
        }
    }
};
template <typename... Ts> struct convert<std::tuple<Ts...>>
{
    static constexpr int     rank = 1;
    static std::tuple<Ts...> read(const view& v)
    {
        return read(v, std::index_sequence_for<Ts...>{});
    }
    template <std::size_t... I>
    static std::tuple<Ts...> read(const view& v, std::index_sequence<I...> /*unused*/)
    {
        xsigma_capi::require(
            (v.rows == 1 || v.columns == 1) && v.size() >= static_cast<int>(sizeof...(Ts)),
            "the range has too few columns");
        return std::tuple<Ts...>{convert<Ts>::read(view{&v[static_cast<int>(I)], 1, 1, 1})...};
    }
    static row write(const std::tuple<Ts...>& v)
    {
        return std::apply([](const Ts&... x) { return row{convert<Ts>::write(x)...}; }, v);
    }
};
template <typename A, typename B> struct convert<std::pair<A, B>>
{
    static constexpr int   rank = 1;
    static std::pair<A, B> read(const view& v)
    {
        auto t = convert<std::tuple<A, B>>::read(v);
        return {std::get<0>(std::move(t)), std::get<1>(std::move(t))};
    }
    static row write(const std::pair<A, B>& v)
    {
        return {convert<A>::write(v.first), convert<B>::write(v.second)};
    }
};
// The first alternative that can read the argument. When none can, the error has all the reasons.
template <typename T> table result(const T& v);
template <typename... Ts> struct convert<std::variant<Ts...>>
{
    static constexpr int rank = ((convert<Ts>::rank == 0) && ...) ? 0 : 2;  // of several sizes
    static std::variant<Ts...> read(const view& v)
    {
        if constexpr (rank == 0)
        {
            one_value(v);
        }
        return read(v, std::index_sequence_for<Ts...>{});
    }
    template <std::size_t... I>
    static std::variant<Ts...> read(const view& v, std::index_sequence<I...> /*unused*/)
    {
        std::optional<std::variant<Ts...>> out;
        std::string                        why;
        (void)(take<I, Ts>(v, out, why) || ...);
        xsigma_capi::require(out.has_value(), why.c_str());
        return std::move(*out);
    }
    static auto write(const std::variant<Ts...>& v)
    {
        return std::visit(
            [](const auto& x)
            {
                if constexpr (rank == 0)
                {
                    return output(convert<std::decay_t<decltype(x)>>::write(x));
                }
                else
                {
                    return result(x);
                }
            },
            v);
    }

private:
    template <std::size_t I, typename T>
    static bool take(const view& v, std::optional<std::variant<Ts...>>& out, std::string& why)
    {
        try
        {
            out.emplace(std::in_place_index<I>, convert<T>::read(v));
            return true;
        }
        catch (const std::exception& e)
        {
            why += (why.empty() ? "" : "; ") + std::string(e.what());
            return false;
        }
    }
};
// Blank cells at the end are ignored, so a formula can refer to a longer range than it needs.
template <typename T> struct convert<std::vector<T>>
{
    static constexpr int  rank = convert<T>::rank + 1;
    static std::vector<T> read(const view& v)
    {
        std::vector<T> out;
        if constexpr (rank == 1)
        {
            xsigma_capi::require(v.rows == 1 || v.columns == 1, "expected one row or one column");
            int n = v.size();
            while (n > 0 && blank(v[n - 1]))
            {
                --n;
            }
            for (int i = 0; i < n; ++i)
            {
                out.push_back(convert<T>::read(view{&v[i], 1, 1, 1}));
            }
        }
        else
        {
            int n = v.rows * v.columns;
            while (n > 0 && blank(v[n - 1]))
            {
                --n;
            }
            const int rows = (n + v.columns - 1) / v.columns;
            for (int r = 0; r < rows; ++r)
            {
                out.push_back(convert<T>::read(v.part(r, 0)));
            }
        }
        return out;
    }
    template <typename Range> static auto write(const Range& v)
    {
        if constexpr (rank == 1)
        {
            row out;
            for (const auto& x : v)
            {
                out.push_back(convert<T>::write(x));
            }
            return out;
        }
        else
        {
            table out;
            for (const auto& x : v)
            {
                out.rows.push_back(convert<T>::write(x));
            }
            return out;
        }
    }
};
// One row per entry: the key, then the value.
template <typename M> struct convert_map
{
    static constexpr int rank = 2;
    static M             read(const view& v)
    {
        M   out;
        int n = v.rows * v.columns;
        while (n > 0 && blank(v[n - 1]))
        {
            --n;
        }
        for (int r = 0; r * v.columns < n; ++r)
        {
            xsigma_capi::require(v.columns >= 2, "expected a key column and a value column");
            view value = v.part(r, 1);
            if constexpr (convert<typename M::mapped_type>::rank == 0)
            {
                value.columns = 1;
            }
            out.insert_or_assign(convert<typename M::key_type>::read(view{&v.at(r, 0), 1, 1, 1}),
                convert<typename M::mapped_type>::read(value));
        }
        return out;
    }
    static table write(const M& v)
    {
        table out;
        for (const auto& [key, value] : v)
        {
            row line{convert<typename M::key_type>::write(key)};
            if constexpr (convert<typename M::mapped_type>::rank == 0)
            {
                line.push_back(convert<typename M::mapped_type>::write(value));
            }
            else
            {
                for (auto& x : convert<typename M::mapped_type>::write(value))
                {
                    line.push_back(x);
                }
            }
            out.rows.push_back(std::move(line));
        }
        return out;
    }
};
template <typename K, typename V> struct convert<std::map<K, V>> : convert_map<std::map<K, V>>
{
};
template <typename K, typename V>
struct convert<std::unordered_map<K, V>> : convert_map<std::unordered_map<K, V>>
{
};

//---------------------------------------------------------------------- used by each function
template <typename F> auto named(const char* name, F&& read)
{
    try
    {
        return read();
    }
    catch (const std::invalid_argument& e)
    {
        throw std::invalid_argument(std::string(name) + ": " + e.what());
    }
}

template <typename T> T argument(const cell* c, const char* name)
{
    return named(name, [&] { return convert<T>::read(look(c)); });
}

// An object passed by pointer: blank is nullptr.
template <typename T> std::shared_ptr<T> pointer(const cell* c, const char* name)
{
    if (blank(*c))
    {
        return nullptr;
    }
    return argument<std::shared_ptr<T>>(c, name);
}

// The arguments of .MAKE: the name of a field, its value, another name, and so on, in any order.
// Names rather than positions, so that formulas keep their meaning when the C++ fields move.
class fields
{
public:
    fields(std::initializer_list<const cell*> pairs, std::vector<const char*> names);
    const cell* value(const char* name) const;  // nullptr: keep the default

private:
    std::map<std::string_view, const cell*> given_;
};

// The object a method is called on: the object of that cell, or for a class that is given as text,
// the object that the text makes.
template <typename T> std::shared_ptr<xsigma_object> self(const cell* c)
{
    return named("object",
        [&]
        {
            one_value(look(c));
            if constexpr (text_object<std::remove_const_t<T>>::available)
            {
                if (makes_object(look(c)[0]))
                {
                    return std::shared_ptr<xsigma_object>(
                        xsigma_capi::wrap(made_from_text<T>(look(c)[0])));
                }
            }
            return find(look(c)[0]);
        });
}

// A list is returned as a column, a tuple as a row.
template <typename T> struct is_list : std::false_type
{
};
template <typename T> struct is_list<std::vector<T>> : std::true_type
{
};
template <typename T> struct is_list<std::optional<T>> : is_list<T>
{
};

inline table put(output v)
{
    return {{{std::move(v)}}};
}
inline table put(table v)
{
    return v;
}

template <typename T> table result(const T& v)
{
    auto out = convert<T>::write(v);
    if constexpr (!std::is_same_v<decltype(out), row>)
    {
        return put(std::move(out));
    }
    else if constexpr (is_list<T>::value)
    {
        table column;
        for (auto& x : out)
        {
            column.rows.push_back({std::move(x)});
        }
        return column;
    }
    else
    {
        return {{std::move(out)}};
    }
}

//---------------------------------------------------------------------- registration
struct function_info
{
    const char*                                      symbol;  // exported C name
    const char*                                      name;    // name in Excel
    const char*                                      help;
    bool                                             threadsafe;
    bool                                             changes;    // calculated every time
    std::vector<std::pair<const char*, const char*>> arguments;  // name, help
};

// Defined by the generated source.
const char*                       addin_title();
const char*                       addin_prefix();
const std::vector<function_info>& functions();
}  // namespace xsigma_xll
