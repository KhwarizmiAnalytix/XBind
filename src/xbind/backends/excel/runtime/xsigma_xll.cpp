// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#include "xsigma_xll.h"

#include "xsigma_log_window.h"

#include <cctype>
#include <chrono>
#include <ctime>
#include <deque>
#include <mutex>
#include <random>

#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#endif

namespace xsigma_xll
{
namespace
{
excel_function& entry_point()
{
    static excel_function function = nullptr;
    return function;
}

std::mutex& error_guard()
{
    static std::mutex guard;
    return guard;
}
std::string& last_error()
{
    static std::string text;
    return text;
}
void set_last_error(const std::string& text)
{
    {
        const std::lock_guard<std::mutex> lock(error_guard());
        last_error() = text;
    }
    write_log(true, text);
}

//---------------------------------------------------------------------- text
std::string to_utf8(const char16_t* s, std::size_t n)
{
    std::string out;
    for (std::size_t i = 0; i < n; ++i)
    {
        uint32_t c = s[i];
        if (c >= 0xD800 && c < 0xDC00 && i + 1 < n && s[i + 1] >= 0xDC00 && s[i + 1] < 0xE000)
        {
            c = 0x10000 + ((c - 0xD800) << 10) + (s[++i] - 0xDC00U);
        }
        if (c < 0x80)
        {
            out += static_cast<char>(c);
            continue;
        }
        if (c < 0x800)
        {
            out += static_cast<char>(0xC0 | (c >> 6));
        }
        else
        {
            if (c < 0x10000)
            {
                out += static_cast<char>(0xE0 | (c >> 12));
            }
            else
            {
                out += static_cast<char>(0xF0 | (c >> 18));
                out += static_cast<char>(0x80 | ((c >> 12) & 0x3F));
            }
            out += static_cast<char>(0x80 | ((c >> 6) & 0x3F));
        }
        out += static_cast<char>(0x80 | (c & 0x3F));
    }
    return out;
}

// With the length in front, as Excel stores text. Text over `limit` characters is cut.
std::u16string to_excel(const std::string& s, std::size_t limit)
{
    std::u16string out(1, u'\0');
    for (std::size_t i = 0; i < s.size();)
    {
        const auto  b     = static_cast<unsigned char>(s[i]);
        const int   extra = b < 0x80 ? 0 : b >= 0xF0 ? 3 : b >= 0xE0 ? 2 : b >= 0xC0 ? 1 : -1;
        uint32_t    c     = extra <= 0 ? b : b & (0x3FU >> extra);
        std::size_t next  = i + 1;
        for (int k = 0; k < extra; ++k, ++next)
        {
            if (next >= s.size() || (static_cast<unsigned char>(s[next]) & 0xC0) != 0x80)
            {
                c = 0xFFFD;
                break;
            }
            c = (c << 6) | (static_cast<unsigned char>(s[next]) & 0x3FU);
        }
        i = next;
        if (extra < 0)
        {
            c = 0xFFFD;
        }
        if (out.size() + (c >= 0x10000 ? 1 : 0) > limit)
        {
            break;
        }
        if (c < 0x10000)
        {
            out += static_cast<char16_t>(c);
            continue;
        }
        out += static_cast<char16_t>(0xD800 + ((c - 0x10000) >> 10));
        out += static_cast<char16_t>(0xDC00 + ((c - 0x10000) & 0x3FF));
    }
    out[0] = static_cast<char16_t>(out.size() - 1);
    return out;
}
constexpr std::size_t MAX_CELL = 32767;
constexpr std::size_t MAX_HELP = 255;

cell text_cell(const std::u16string& s)
{
    cell c{};
    c.text = s.c_str();
    c.type = TEXT;
    return c;
}

//---------------------------------------------------------------------- results
// `head` is first, so the address Excel gives back to xlAutoFree12 is the address of this.
struct holder
{
    cell                        head{};
    std::vector<cell>           cells;
    std::vector<std::u16string> texts;
};

cell* error_result(int32_t code)
{
    auto* h       = new holder;
    h->head.error = code;
    h->head.type  = ERROR_VALUE | FREE_BY_ADDIN;
    return &h->head;
}

cell* to_excel(const table& t)
{
    std::size_t columns = 0;
    for (const auto& r : t.rows)
    {
        columns = std::max(columns, r.size());
    }
    if (t.rows.empty() || columns == 0)
    {
        return error_result(ERROR_NA);
    }
    xsigma_capi::require(
        t.rows.size() <= 1048576 && columns <= 16384, "the result is larger than a sheet");
    auto h = std::make_unique<holder>();
    h->cells.resize(t.rows.size() * columns);
    h->texts.reserve(h->cells.size());
    for (std::size_t r = 0; r < t.rows.size(); ++r)
    {
        for (std::size_t c = 0; c < columns; ++c)
        {
            cell& to = h->cells[r * columns + c];
            if (c >= t.rows[r].size())
            {
                to.error = ERROR_NA;
                to.type  = ERROR_VALUE;
                continue;
            }
            const output& from = t.rows[r][c];
            if (const auto* number = std::get_if<double>(&from))
            {
                to.number = *number;
                to.type   = NUMBER;
            }
            else if (const auto* flag = std::get_if<bool>(&from))
            {
                to.boolean = *flag ? 1 : 0;
                to.type    = BOOLEAN;
            }
            else if (const auto* text = std::get_if<std::string>(&from))
            {
                h->texts.push_back(to_excel(*text, MAX_CELL));
                to = text_cell(h->texts.back());
            }
            else
            {
                to.error = ERROR_NA;
                to.type  = ERROR_VALUE;
            }
        }
    }
    if (h->cells.size() == 1)
    {
        h->head = h->cells[0];
    }
    else
    {
        h->head.array.cells   = h->cells.data();
        h->head.array.rows    = static_cast<int32_t>(t.rows.size());
        h->head.array.columns = static_cast<int32_t>(columns);
        h->head.type          = ARRAY;
    }
    h->head.type |= FREE_BY_ADDIN;
    return &h.release()->head;
}

//---------------------------------------------------------------------- handles
struct cache
{
    std::mutex                                            guard;
    std::map<std::string, std::shared_ptr<xsigma_object>> objects;
    std::map<std::string, std::vector<std::string>>       by_cell;
    std::deque<std::string>                               replaced;  // oldest first
    int64_t                                               next = 1;
};
constexpr std::size_t MAX_REPLACED = 256;
cache&                handles()
{
    static cache c;
    return c;
}

// Different each time Excel starts (and for each add-in).
const std::string& session()
{
    static const std::string word = []
    {
        std::random_device seed;
        uint64_t           x =
            (static_cast<uint64_t>(seed()) << 32) ^ seed() ^
            static_cast<uint64_t>(std::chrono::system_clock::now().time_since_epoch().count());
        std::string text;
        for (int i = 0; i < 6; ++i, x /= 36)
        {
            text += "0123456789abcdefghijklmnopqrstuvwxyz"[x % 36];
        }
        return text;
    }();
    return word;
}

// The cell whose formula this thread is calculating; set once per call, when first needed.
thread_local std::optional<std::string> current_cell;

std::string calling_cell()
{
    cell at{};
    try
    {
        call_excel(CALLER, &at, {});
    }
    catch (const std::exception&)
    {
        return "";
    }
    std::string key;
    if ((at.type & TYPE_BITS) == HERE)
    {
        cell sheet{};
        call_excel(SHEET_NAME, &sheet, {&at});
        key = to_text(sheet) + "!" + std::to_string(at.here.at.row_first) + "," +
              std::to_string(at.here.at.column_first);
        cell* s = &sheet;
        entry_point()(FREE, 1, &s, nullptr);
    }
    cell* a = &at;
    entry_point()(FREE, 1, &a, nullptr);
    return key;  // "" when called from VBA: such objects are never dropped
}
}  // namespace

void call_excel(int function, cell* result, std::initializer_list<cell*> arguments)
{
#if defined(_WIN32)
    if (entry_point() == nullptr)
    {
        entry_point() = reinterpret_cast<excel_function>(
            reinterpret_cast<void*>(::GetProcAddress(::GetModuleHandleW(nullptr), "MdCallBack12")));
    }
#endif
    if (entry_point() == nullptr)
    {
        throw std::runtime_error("not running in Excel");
    }
    std::vector<cell*> list(arguments);
    const int status = entry_point()(function, static_cast<int>(list.size()), list.data(), result);
    if (status != 0)
    {
        throw std::runtime_error("Excel refused function " + std::to_string(function) +
                                 " with status " + std::to_string(status));
    }
}

std::string handle_time()
{
    const auto now = std::chrono::system_clock::to_time_t(std::chrono::system_clock::now());
    std::tm    local{};
#if defined(_WIN32)
    if (localtime_s(&local, &now) != 0)
#else
    if (localtime_r(&now, &local) == nullptr)
#endif
    {
        throw std::runtime_error("cannot read local time");
    }
    char text[9]{};
    std::strftime(text, sizeof(text), "%H:%M:%S", &local);
    return text;
}

std::string default_label(const xsigma_object* object)
{
    const std::string kind = object->type;
    return kind.substr(kind.rfind(':') + 1) + ":" + session();
}

bool makes_object(const cell& at)
{
    if ((at.type & TYPE_BITS) != TEXT)
    {
        return false;
    }
    const auto id = to_text(at);
    if (id.find(':') != std::string::npos)
    {
        return false;
    }
    auto&                             c = handles();
    const std::lock_guard<std::mutex> lock(c.guard);
    return c.objects.count(id) == 0;
}

std::string keep(xsigma_object* object)
{
    std::shared_ptr<xsigma_object> owned(object);
    const auto kind = handle_label(object);           // call client code outside the cache lock
    std::vector<std::shared_ptr<xsigma_object>> old;  // destroyed after the lock is released
    const bool                                  first = !current_cell.has_value();
    if (first)
    {
        current_cell = calling_cell();
    }
    cache&                            c = handles();
    const std::lock_guard<std::mutex> lock(c.guard);
    if (first && !current_cell->empty())
    {
        auto& ids = c.by_cell[*current_cell];
        c.replaced.insert(c.replaced.end(), ids.begin(), ids.end());
        ids.clear();
        for (; c.replaced.size() > MAX_REPLACED; c.replaced.pop_front())
        {
            old.push_back(std::move(c.objects[c.replaced.front()]));
            c.objects.erase(c.replaced.front());
        }
    }
    std::string id = kind + "-" + std::to_string(c.next++);
    if (id.size() > MAX_CELL && to_excel(id, MAX_CELL + 1).size() > MAX_CELL + 1)
    {
        throw std::invalid_argument("Excel object name exceeds the cell text limit");
    }
    c.objects.emplace(id, std::move(owned));
    if (!current_cell->empty())
    {
        c.by_cell[*current_cell].push_back(id);
    }
    return id;
}

std::shared_ptr<xsigma_object> find(const cell& at)
{
    const std::string                 id = to_text(at);
    cache&                            c  = handles();
    const std::lock_guard<std::mutex> lock(c.guard);
    const auto                        found = c.objects.find(id);
    if (found != c.objects.end())
    {
        return found->second;
    }
    const bool ours = id.find(":" + session() + "-") != std::string::npos;
    throw std::invalid_argument(
        "there is no object called \"" + id + "\"" +
        (ours || id.find(':') == std::string::npos ? "" : " in this session of Excel") +
        "; calculate the cell that makes it again" +
        (ours ? "" : " (Ctrl+Alt+F9 does it for all)"));
}

//---------------------------------------------------------------------- arguments
view look(const cell* a)
{
    if ((a->type & TYPE_BITS) == ARRAY)
    {
        return {a->array.cells, a->array.rows, a->array.columns, a->array.columns};
    }
    return {a, 1, 1, 1};
}

bool blank(const cell& c)
{
    const uint32_t type = c.type & TYPE_BITS;
    if (type == ERROR_VALUE)
    {
        throw error_in_cell{c.error};
    }
    return type == MISSING || type == EMPTY || (type == TEXT && c.text[0] == 0);
}

double to_number(const cell& c)
{
    switch (c.type & TYPE_BITS)
    {
    case NUMBER:
        return c.number;
    case INTEGER:
        return c.integer;
    case ERROR_VALUE:
        throw error_in_cell{c.error};
    default:
        throw std::invalid_argument("expected a number");
    }
}

bool to_bool(const cell& c)
{
    if ((c.type & TYPE_BITS) == BOOLEAN)
    {
        return c.boolean != 0;
    }
    if ((c.type & TYPE_BITS) == TEXT)
    {
        throw std::invalid_argument("expected TRUE or FALSE");
    }
    return to_number(c) != 0;
}

std::string to_text(const cell& c)
{
    switch (c.type & TYPE_BITS)
    {
    case TEXT:
        return to_utf8(c.text + 1, c.text[0]);
    case BOOLEAN:
        return c.boolean != 0 ? "TRUE" : "FALSE";
    default:
        break;
    }
    const double x = to_number(c);  // a cell holding 360 where the text "360" is meant
    char         buffer[32];
    std::snprintf(buffer, sizeof buffer, "%.15g", x);
    return buffer;
}

bool same_word(const std::string& a, const char* b)
{
    std::size_t i = 0;
    for (; i < a.size() && b[i] != 0; ++i)
    {
        if (std::toupper(static_cast<unsigned char>(a[i])) !=
            std::toupper(static_cast<unsigned char>(b[i])))
        {
            return false;
        }
    }
    return i == a.size() && b[i] == 0;
}

// Excel counts days from 1900-01-01 = 1, and has a day 60 (1900-02-29) that never existed.
int to_date(const cell& c)
{
    using namespace std::chrono;
    const double x = to_number(c);
    xsigma_capi::require(x >= 1 && x < 2958466 && x != 60, "expected a date");
    xsigma_capi::require(x == std::floor(x), "expected a date without a time of day");
    const year_month_day d{
        sys_days{year{1899} / 12 / 31} + days{static_cast<int>(x) - (x > 60 ? 1 : 0)}};
    return static_cast<int>(d.year()) * 10000 +
           static_cast<int>(static_cast<unsigned>(d.month())) * 100 +
           static_cast<int>(static_cast<unsigned>(d.day()));
}

double from_date(int yyyymmdd)
{
    using namespace std::chrono;
    const sys_days day{year{yyyymmdd / 10000} / (yyyymmdd / 100 % 100) / (yyyymmdd % 100)};
    const auto     n = (day - sys_days{year{1899} / 12 / 31}).count();
    if (n < 1)
    {
        throw std::runtime_error("Excel has no dates before 1900");
    }
    return static_cast<double>(n + (n >= 60 ? 1 : 0));
}

bool unset(const cell* a)
{
    const uint32_t type = a->type & TYPE_BITS;
    return type == MISSING || type == EMPTY;
}

int count(std::initializer_list<const cell*> arguments, std::initializer_list<int> allowed)
{
    int given = 0;
    int i     = 0;
    for (const cell* a : arguments)
    {
        ++i;
        if (!unset(a))
        {
            given = i;
        }
    }
    for (const int n : allowed)
    {
        if (n >= given)
        {
            return n;
        }
    }
    return given;  // not reached: the largest allowed number is the number of arguments
}

fields::fields(std::initializer_list<const cell*> pairs, std::vector<const char*> names)
{
    for (const auto* at = pairs.begin(); at != pairs.end(); at += 2)
    {
        const cell* value = at[1];
        if (unset(at[0]) && unset(value))
        {
            continue;
        }
        const std::string name = unset(at[0]) ? "" : to_text(*at[0]);
        std::string       known;
        const char*       found = nullptr;
        for (const char* n : names)
        {
            if (same_word(name, n))
            {
                found = n;
            }
            known += (known.empty() ? "" : ", ") + std::string(n);
        }
        if (found == nullptr)
        {
            throw std::invalid_argument("there is no field \"" + name +
                                        "\"; give the name of a field before each value: " + known);
        }
        if (!given_.emplace(found, value).second)
        {
            throw std::invalid_argument(std::string(found) + " is given twice");
        }
    }
}

const cell* fields::value(const char* name) const
{
    const auto found = given_.find(name);
    return found == given_.end() || unset(found->second) ? nullptr : found->second;
}

cell* finish(const char* name, const std::function<table()>& body)
{
    current_cell.reset();
    const auto fail = [name](const char* what)
    {
        set_last_error(std::string(name) + ": " + what);
        return error_result(ERROR_VALUE_CODE);
    };
    try
    {
        return to_excel(body());
    }
    catch (const error_in_cell& e)
    {
        return error_result(e.code);
    }
    catch (const std::exception& e)
    {
        return fail(e.what());
    }
    catch (...)
    {
        return fail("unknown C++ exception");
    }
}

namespace
{
void add(const function_info& f, cell* addin)
{
    std::string types = "Q";
    std::string names;
    for (const auto& a : f.arguments)
    {
        types += 'Q';
        names += names.empty() ? "" : ",";
        names += a.first;
    }
    types += f.threadsafe ? "$" : "";
    types += f.changes ? "!" : "";
    std::vector<std::u16string> texts;
    for (const std::string& s : {std::string(f.symbol),
             types,
             std::string(f.name),
             names,
             std::string("1"),
             std::string(addin_title()),
             std::string(),
             std::string(),
             std::string(f.help)})
    {
        texts.push_back(to_excel(s, MAX_HELP));
    }
    for (const auto& a : f.arguments)
    {
        texts.push_back(to_excel(a.second, MAX_HELP));
    }
    // Excel's Function Wizard cuts the last two characters of the last help text.
    if (!f.arguments.empty())
    {
        texts.back() = to_excel(std::string(f.arguments.back().second) + "  ", MAX_HELP);
    }
    std::vector<cell> cells;
    cells.reserve(texts.size());
    for (const auto& t : texts)
    {
        cells.push_back(text_cell(t));
    }
    std::vector<cell*> list{addin};
    for (auto& c : cells)
    {
        list.push_back(&c);
    }
    cell      done{};
    const int status = entry_point()(REGISTER, static_cast<int>(list.size()), list.data(), &done);
    if (status != 0 || (done.type & TYPE_BITS) == ERROR_VALUE)
    {
        set_last_error(std::string("Excel did not register ") + f.name);
    }
}
}  // namespace
}  // namespace xsigma_xll

using xsigma_xll::cell;

//---------------------------------------------------------------------- called by Excel
XSIGMA_XLL_NAME(SetExcel12EntryPt, 4)
XSIGMA_XLL_EXPORT void XSIGMA_XLL_CALL SetExcel12EntryPt(xsigma_xll::excel_function function)
{
    xsigma_xll::entry_point() = function;
}

XSIGMA_XLL_NAME(xlAutoOpen, 0)
XSIGMA_XLL_EXPORT int XSIGMA_XLL_CALL xlAutoOpen()
{
    try
    {
        xsigma_xll::open_log(xsigma_xll::addin_title());  // first: registration can fail
        cell addin{};
        xsigma_xll::call_excel(xsigma_xll::ADDIN_NAME, &addin, {});
        for (const auto& f : xsigma_xll::functions())
        {
            xsigma_xll::add(f, &addin);
        }
        static const std::string prefix = xsigma_xll::addin_prefix();
        static const std::string error  = prefix + ".LASTERROR";
        static const std::string list   = prefix + ".HANDLES";
        xsigma_xll::add({"xsigma_xll_last_error",
                            error.c_str(),
                            "Why the last #VALUE! was returned.",
                            false,
                            true,
                            {}},
            &addin);
        xsigma_xll::add({"xsigma_xll_handles",
                            list.c_str(),
                            "The objects made by formulas, and their cells.",
                            false,
                            true,
                            {}},
            &addin);
        static const std::string log = prefix + ".SHOWLOG";
        xsigma_xll::add({"xsigma_xll_show_log",
                            log.c_str(),
                            "Shows the log window again after it was closed.",
                            false,
                            false,
                            {}},
            &addin);
        cell* a = &addin;
        xsigma_xll::entry_point()(xsigma_xll::FREE, 1, &a, nullptr);
        xsigma_xll::write_log(
            false, std::to_string(xsigma_xll::functions().size()) + " functions loaded");
        return 1;
    }
    catch (...)
    {
        return 0;
    }
}

// Excel also calls this when the user then cancels closing it, so the objects are kept.
XSIGMA_XLL_NAME(xlAutoClose, 0)
XSIGMA_XLL_EXPORT int XSIGMA_XLL_CALL xlAutoClose()
{
    return 1;
}

XSIGMA_XLL_NAME(xlAutoFree12, 4)
XSIGMA_XLL_EXPORT void XSIGMA_XLL_CALL xlAutoFree12(cell* result)
{
    delete reinterpret_cast<xsigma_xll::holder*>(result);
}

// The add-in's name in the Add-Ins dialog.
XSIGMA_XLL_NAME(xlAddInManagerInfo12, 4)
XSIGMA_XLL_EXPORT cell* XSIGMA_XLL_CALL xlAddInManagerInfo12(const cell* action)
{
    return xsigma_xll::finish("xlAddInManagerInfo12",
        [action]
        {
            xsigma_capi::require(xsigma_xll::to_number(*action) == 1, "unknown action");
            return xsigma_xll::put(std::string(xsigma_xll::addin_title()));
        });
}

XSIGMA_XLL_NAME(xsigma_xll_last_error, 0)
XSIGMA_XLL_EXPORT cell* XSIGMA_XLL_CALL xsigma_xll_last_error()
{
    std::string text;
    {
        const std::lock_guard<std::mutex> lock(xsigma_xll::error_guard());
        text = xsigma_xll::last_error();
    }
    return xsigma_xll::finish("LASTERROR", [&text] { return xsigma_xll::put(text); });
}

XSIGMA_XLL_NAME(xsigma_xll_show_log, 0)
XSIGMA_XLL_EXPORT cell* XSIGMA_XLL_CALL xsigma_xll_show_log()
{
    return xsigma_xll::finish("SHOWLOG",
        []
        {
            xsigma_xll::show_log();
            return xsigma_xll::put(true);
        });
}

XSIGMA_XLL_NAME(xsigma_xll_handles, 0)
XSIGMA_XLL_EXPORT cell* XSIGMA_XLL_CALL xsigma_xll_handles()
{
    return xsigma_xll::finish("HANDLES",
        []
        {
            auto&                              c = xsigma_xll::handles();
            const std::lock_guard<std::mutex>  lock(c.guard);
            std::map<std::string, std::string> cells;
            for (const auto& [at, ids] : c.by_cell)
            {
                for (const auto& id : ids)
                {
                    cells[id] = at;
                }
            }
            for (const auto& id : c.replaced)
            {
                cells[id] = "(replaced)";
            }
            xsigma_xll::table out;
            for (const auto& [id, object] : c.objects)
            {
                out.rows.push_back({id, std::string(object->type), cells[id]});
            }
            return out;
        });
}
