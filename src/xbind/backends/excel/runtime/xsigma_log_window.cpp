// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#include "xsigma_log_window.h"

// Logging is there when the library the add-in is made from was built with it.
#if __has_include("include/logger/logger.h")
#include "include/logger/logger.h"
#define XSIGMA_XLL_LOGGING 1
#endif

#if defined(_WIN32)

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <commdlg.h>
#include <dwmapi.h>
#include <objidl.h>
#include <richedit.h>
#include <uxtheme.h>

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cwchar>
#include <cwctype>
#include <iterator>
#include <thread>
#include <utility>
#include <vector>

// GDI+ (rounded, smooth shapes) needs these two with NOMINMAX.
using std::max;
using std::min;
#include <gdiplus.h>

#pragma comment(lib, "user32")
#pragma comment(lib, "gdi32")
#pragma comment(lib, "comdlg32")
#pragma comment(lib, "gdiplus")
#pragma comment(lib, "dwmapi")
#pragma comment(lib, "uxtheme")
#pragma comment(lib, "advapi32")

namespace xsigma_xll
{
namespace
{
enum severity : ULONG_PTR
{
    INFO_LINE,
    WARNING_LINE,
    ERROR_LINE
};

// Add-ins built at different times talk to one window: change the number with the protocol.
constexpr wchar_t   WINDOW_CLASS[] = L"XSigmaLogWindow1";
constexpr ULONG_PTR LINE_MESSAGE   = 0x58534C00;  // WM_COPYDATA: LINE_MESSAGE + severity
constexpr UINT      SHOW_MESSAGE   = WM_APP + 1;
constexpr int       MAX_TEXT       = 1 << 20;  // characters; then the older half is dropped

// The window's own layout and limits.
constexpr int         TITLE_HEIGHT   = 38;  // the title bar with the traffic lights
constexpr int         TOOLBAR_HEIGHT = 40;
constexpr int         HEADER_HEIGHT  = 22;
constexpr int         CONTROL_HEIGHT = 26;
constexpr int         EDGE_WIDTH     = 6;  // the grip to resize the window
constexpr int         SPLIT_WIDTH    = 6;
constexpr int         MIN_PANE_WIDTH = 120;
constexpr UINT_PTR    TIMER_SEARCH   = 1;  // typing in the search box settles
constexpr UINT_PTR    TIMER_FLUSH    = 2;  // new live lines are drawn together
constexpr long long   MAX_FILE_BYTES = 8ll << 20;  // a longer file is read from its end
constexpr COLORREF    HIT_COLOR      = RGB(255, 235, 59);

enum control : int
{
    ID_INFO = 101,
    ID_WARN,
    ID_ERROR,
    ID_COLORS,
    ID_SEARCH,
    ID_PREV,
    ID_NEXT,
    ID_ONLY,
    ID_OPEN,
    ID_RELOAD,
    ID_CLOSE,
    ID_THEME
};

// The two looks of the text displayers, white or black: the switch changes only these.
struct palette
{
    COLORREF text_bg;
    COLORREF text;
    COLORREF warn;
    COLORREF error;
};

constexpr palette LIGHT_LOOK = {RGB(255, 255, 255), RGB(29, 29, 31), RGB(190, 90, 0), RGB(200, 0, 21)};
constexpr palette DARK_LOOK  = {RGB(16, 16, 18), RGB(229, 229, 231), RGB(255, 159, 10), RGB(255, 85, 72)};

// The rest of the window (title bar, toolbar, headers): Excel's own colors, whatever the switch says.
struct frame_palette
{
    COLORREF title;           // Excel green
    COLORREF title_inactive;  // when another window is in front
    COLORREF title_text;
    COLORREF bar;             // toolbar and headers: the light gray of Excel's ribbon
    COLORREF hairline;
    COLORREF text;
    COLORREF dim;             // secondary text
    COLORREF field;           // the search box
    COLORREF field_edge;
    COLORREF chip_off;        // a toggle that is off
    COLORREF button;
    COLORREF button_edge;
    COLORREF accent;          // a toggle that is on
    COLORREF light_off;       // traffic lights of a window that is not in front
};

constexpr frame_palette EXCEL_LOOK = {RGB(33, 115, 70),
    RGB(100, 157, 126),
    RGB(255, 255, 255),
    RGB(243, 243, 243),
    RGB(210, 210, 210),
    RGB(38, 38, 38),
    RGB(100, 100, 100),
    RGB(255, 255, 255),
    RGB(196, 196, 196),
    RGB(225, 225, 225),
    RGB(255, 255, 255),
    RGB(196, 196, 196),
    RGB(33, 115, 70),
    RGB(176, 205, 190)};

std::atomic<const char*> addin_name{nullptr};  // set once this add-in is logging

// The window of this Excel, whichever add-in made it.
HWND log_window()
{
    HWND at = nullptr;
    while ((at = ::FindWindowExW(nullptr, at, WINDOW_CLASS, nullptr)) != nullptr)
    {
        DWORD process = 0;
        ::GetWindowThreadProcessId(at, &process);
        if (process == ::GetCurrentProcessId())
        {
            return at;
        }
    }
    return nullptr;
}

//---------------------------------------------------------------- on the window's own thread
using range = std::pair<LONG, LONG>;

struct line
{
    severity     kind;
    std::wstring text;  // no line end
};

// What the toolbar says: which lines are shown, and how.
struct filter
{
    bool         show[3] = {true, true, true};  // by severity
    bool         colors  = true;
    bool         only    = false;  // only the lines holding the search text
    std::wstring needle;           // lower case
};

// A text and the lines it is made from: the live log, or the file beside it.
struct pane
{
    HWND               edit   = nullptr;
    HWND               header = nullptr;
    std::vector<line>  lines;
    std::size_t        chars    = 0;  // of the live lines
    std::size_t        rendered = 0;  // lines drawn so far: the ones after wait for the next flush
    std::size_t        shown    = 0;  // lines that pass the filter
    std::vector<range> hits;       // in the rich edit's own positions
    int                current = -1;
    std::wstring       title;
};

enum class jump
{
    automatic,  // the live log ends at its newest line, a file starts at its first
    first_hit,
    last_hit,
    bottom
};

struct window_state
{
    bool         ready  = false;
    HWND         window = nullptr;
    HWND         search = nullptr;
    HWND         reload = nullptr;
    HWND         close  = nullptr;
    pane         live;
    pane         file;
    pane*        active = &live;  // the one that Next, Previous and F3 step through
    filter       f;
    bool         file_open      = false;
    bool         search_pending = false;
    bool         dragging       = false;
    bool         flush_waits    = false;  // TIMER_FLUSH is set
    double       ratio         = 0.5;  // of the width, for the live log
    int          live_width     = 0;
    std::wstring file_path;
    std::wstring last_dir;
    double       scale = 1.0;  // the screen's DPI over 96: sizes below are for 96

    bool    dark         = true;   // the look: black text displayer, or white
    bool    in_front     = true;   // the window is the active one
    bool    on[ID_THEME + 1] = {};  // the toggles of the toolbar, by control
    HFONT   gui          = nullptr;
    HFONT   title_font   = nullptr;
    HFONT   symbols      = nullptr;
    HBRUSH  chrome_brush = nullptr;
    HBRUSH  field_brush  = nullptr;
    RECT    field{};                // the rounded box around the search text
    int     chrome_h     = 0;       // title bar, toolbar and headers
    bool    lights_hover = false;   // the pointer is over the traffic lights
    bool    tracking     = false;
    int     light_press  = -1;
} ui;

int px(int size)
{
    return static_cast<int>(size * ui.scale + 0.5);
}

const palette& look()
{
    return ui.dark ? DARK_LOOK : LIGHT_LOOK;
}

std::wstring lower(std::wstring s)
{
    if (!s.empty())
    {
        ::CharLowerBuffW(s.data(), static_cast<DWORD>(s.size()));
    }
    return s;
}

COLORREF color_of(severity kind)
{
    const palette& p = look();
    if (!ui.f.colors)
    {
        return p.text;
    }
    return kind == ERROR_LINE ? p.error : kind == WARNING_LINE ? p.warn : p.text;
}

// The severity a line of a file has: the first level word in its start, else the one before it
// (the lines of a stack trace belong to the message above them).
severity detect(const std::wstring& text, severity before)
{
    if (text.size() > 5 && std::wcschr(L"EWIF", text[0]) != nullptr && iswdigit(text[1]) &&
        iswdigit(text[2]) && iswdigit(text[3]) && iswdigit(text[4]) && text[5] == L' ')
    {
        return (text[0] == L'E' || text[0] == L'F') ? ERROR_LINE
               : text[0] == L'W'                   ? WARNING_LINE
                                                   : INFO_LINE;  // glog: E1215 10:00:00.1 ...
    }
    static const std::pair<const wchar_t*, severity> words[] = {{L"error", ERROR_LINE},
        {L"fatal", ERROR_LINE},
        {L"critical", ERROR_LINE},
        {L"warn", WARNING_LINE},
        {L"info", INFO_LINE},
        {L"debug", INFO_LINE},
        {L"trace", INFO_LINE},
        {L"verbose", INFO_LINE}};
    const std::wstring start = lower(text.substr(0, 60));
    std::size_t        best  = std::wstring::npos;
    severity           found = before;
    for (const auto& [word, kind] : words)
    {
        const std::size_t at = start.find(word);
        if (at < best)
        {
            best  = at;
            found = kind;
        }
    }
    return found;
}

bool at_bottom(HWND edit)
{
    SCROLLINFO info{};
    info.cbSize = sizeof info;
    info.fMask  = SIF_RANGE | SIF_PAGE | SIF_POS;
    if (!::GetScrollInfo(edit, SB_VERT, &info))
    {
        return true;
    }
    return info.nPos + static_cast<int>(info.nPage) >= info.nMax - 1;
}

// Puts lines at the end of a pane, those of the same severity in one go.
class writer
{
public:
    explicit writer(pane& p) : pane_(p) {}
    ~writer() { flush(); }
    writer(const writer&)            = delete;
    writer& operator=(const writer&) = delete;

    void add(const line& l)
    {
        if (!ui.f.show[l.kind])
        {
            return;
        }
        if (!text_.empty() && l.kind != kind_)
        {
            flush();
        }
        const std::size_t before = marks_.size();
        if (!ui.f.needle.empty())
        {
            const std::wstring hay = lower(l.text);
            for (std::size_t at = 0; (at = hay.find(ui.f.needle, at)) != std::wstring::npos;
                at += ui.f.needle.size())
            {
                marks_.emplace_back(static_cast<LONG>(text_.size() + at),
                    static_cast<LONG>(text_.size() + at + ui.f.needle.size()));
            }
            if (ui.f.only && marks_.size() == before)
            {
                return;
            }
        }
        kind_ = l.kind;
        text_ += l.text;
        text_ += L'\n';
        ++pane_.shown;
        if (text_.size() > (1u << 16))
        {
            flush();
        }
    }

    void flush()
    {
        if (text_.empty())
        {
            return;
        }
        const HWND edit = pane_.edit;
        ::SendMessageW(edit, EM_SETSEL, static_cast<WPARAM>(-1), static_cast<LPARAM>(-1));
        CHARRANGE end{};
        ::SendMessageW(edit, EM_EXGETSEL, 0, reinterpret_cast<LPARAM>(&end));

        CHARFORMAT2W format{};
        format.cbSize      = sizeof format;
        format.dwMask      = CFM_COLOR | CFM_BACKCOLOR | CFM_BOLD;
        format.dwEffects   = CFE_AUTOBACKCOLOR | (ui.f.colors && kind_ == ERROR_LINE ? CFE_BOLD : 0);
        format.crTextColor = color_of(kind_);
        ::SendMessageW(edit, EM_SETCHARFORMAT, SCF_SELECTION, reinterpret_cast<LPARAM>(&format));
        ::SendMessageW(edit, EM_REPLACESEL, FALSE, reinterpret_cast<LPARAM>(text_.c_str()));

        CHARFORMAT2W mark{};
        mark.cbSize      = sizeof mark;
        mark.dwMask      = CFM_BACKCOLOR | CFM_COLOR;
        mark.crBackColor = HIT_COLOR;
        mark.crTextColor = RGB(0, 0, 0);  // readable on the yellow in both looks
        for (const auto& [from, to] : marks_)
        {
            ::SendMessageW(edit, EM_SETSEL, end.cpMin + from, end.cpMin + to);
            ::SendMessageW(edit, EM_SETCHARFORMAT, SCF_SELECTION, reinterpret_cast<LPARAM>(&mark));
            pane_.hits.emplace_back(end.cpMin + from, end.cpMin + to);
        }
        ::SendMessageW(edit, EM_SETSEL, static_cast<WPARAM>(-1), static_cast<LPARAM>(-1));
        text_.clear();
        marks_.clear();
    }

private:
    pane&              pane_;
    severity           kind_ = INFO_LINE;
    std::wstring       text_;
    std::vector<range> marks_;  // in text_
};

void update_header(pane& p)
{
    wchar_t text[700];
    std::swprintf(text,
        std::size(text),
        L"%ls%ls   -   %zu of %zu lines",
        ui.active == &p ? L"> " : L"",
        p.title.c_str(),
        p.shown,
        p.lines.size());
    std::wstring all = text;
    if (!ui.f.needle.empty())
    {
        if (p.hits.empty())
        {
            all += L"   -   no match";
        }
        else
        {
            wchar_t hit[64];
            std::swprintf(hit,
                std::size(hit),
                L"   -   match %d of %zu",
                p.current + 1,
                p.hits.size());
            all += hit;
        }
    }
    ::SetWindowTextW(p.header, all.c_str());
}

void update_headers()
{
    update_header(ui.live);
    if (ui.file_open)
    {
        update_header(ui.file);
    }
}

void select_hit(pane& p, int index)
{
    p.current         = index;
    const range& hit  = p.hits[static_cast<std::size_t>(index)];
    ::SendMessageW(p.edit, EM_SETSEL, hit.first, hit.second);
    ::SendMessageW(p.edit, EM_SCROLLCARET, 0, 0);
}

// Draws the pane again from its lines, for the filter now in the toolbar.
void rebuild(pane& p, jump where)
{
    ::SendMessageW(p.edit, WM_SETREDRAW, FALSE, 0);
    ::SetWindowTextW(p.edit, L"");
    p.hits.clear();
    p.current = -1;
    p.shown   = 0;
    {
        writer w(p);
        for (const line& l : p.lines)
        {
            w.add(l);
        }
    }
    p.rendered = p.lines.size();
    ::SendMessageW(p.edit, WM_SETREDRAW, TRUE, 0);
    ::InvalidateRect(p.edit, nullptr, TRUE);

    const bool is_live = &p == &ui.live;
    if (where == jump::first_hit && !p.hits.empty())
    {
        select_hit(p, 0);
    }
    else if (where == jump::last_hit && !p.hits.empty())
    {
        select_hit(p, static_cast<int>(p.hits.size()) - 1);
    }
    else if (where == jump::bottom || (where == jump::automatic && is_live))
    {
        ::SendMessageW(p.edit, WM_VSCROLL, SB_BOTTOM, 0);
    }
    else
    {
        ::SendMessageW(p.edit, EM_SETSEL, 0, 0);
        ::SendMessageW(p.edit, WM_VSCROLL, SB_TOP, 0);
    }
    update_header(p);
}

bool checked(int id)
{
    return ui.on[id];
}

// Reads the toolbar, then draws both panes again. A changed search text goes to its first match
// (the newest, in the live log).
void apply(bool search_changed)
{
    ::KillTimer(ui.window, TIMER_SEARCH);
    ui.search_pending = false;

    ui.f.show[INFO_LINE]    = checked(ID_INFO);
    ui.f.show[WARNING_LINE] = checked(ID_WARN);
    ui.f.show[ERROR_LINE]   = checked(ID_ERROR);
    ui.f.colors             = checked(ID_COLORS);
    ui.f.only               = checked(ID_ONLY);
    wchar_t typed[512];
    const int size = ::GetWindowTextW(ui.search, typed, static_cast<int>(std::size(typed)));
    ui.f.needle    = lower(std::wstring(typed, static_cast<std::size_t>(size)));

    const bool go = search_changed && !ui.f.needle.empty();
    rebuild(ui.live, go ? jump::last_hit : jump::automatic);
    if (ui.file_open)
    {
        rebuild(ui.file, go ? jump::first_hit : jump::automatic);
    }
}

void step(int direction)
{
    if (ui.search_pending)
    {
        apply(true);
        return;
    }
    pane& p = *ui.active;
    if (p.hits.empty())
    {
        return;
    }
    const int count = static_cast<int>(p.hits.size());
    const int next  = p.current < 0 ? (direction > 0 ? 0 : count - 1)
                                     : (p.current + direction + count) % count;
    select_hit(p, next);
    update_header(p);
}

//---------------------------------------------------------------- the file beside the log
// The text of a file, UTF-8 (or UTF-16 with its mark), else the system's code page.
std::wstring decode(const std::string& bytes)
{
    if (bytes.size() >= 2 && static_cast<unsigned char>(bytes[0]) == 0xFF &&
        static_cast<unsigned char>(bytes[1]) == 0xFE)
    {
        return std::wstring(reinterpret_cast<const wchar_t*>(bytes.data() + 2),
            (bytes.size() - 2) / sizeof(wchar_t));
    }
    const std::size_t skip =
        bytes.size() >= 3 && bytes.compare(0, 3, "\xEF\xBB\xBF") == 0 ? 3 : 0;
    const char* data = bytes.data() + skip;
    const int   size = static_cast<int>(bytes.size() - skip);
    UINT        page = CP_UTF8;
    DWORD       flag = MB_ERR_INVALID_CHARS;
    int         need = ::MultiByteToWideChar(page, flag, data, size, nullptr, 0);
    if (need == 0 && size > 0)
    {
        page = CP_ACP;
        flag = 0;
        need = ::MultiByteToWideChar(page, flag, data, size, nullptr, 0);
    }
    std::wstring out(static_cast<std::size_t>(need), L'\0');
    ::MultiByteToWideChar(page, flag, data, size, out.data(), need);
    return out;
}

bool read_file(const std::wstring& path, std::vector<line>& out, bool& from_end)
{
    const HANDLE file = ::CreateFileW(path.c_str(),
        GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,  // its logger may still write
        nullptr,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        nullptr);
    if (file == INVALID_HANDLE_VALUE)
    {
        return false;
    }
    LARGE_INTEGER size{};
    ::GetFileSizeEx(file, &size);
    from_end = size.QuadPart > MAX_FILE_BYTES;
    if (from_end)
    {
        LARGE_INTEGER at{};
        at.QuadPart = size.QuadPart - MAX_FILE_BYTES;
        ::SetFilePointerEx(file, at, nullptr, FILE_BEGIN);
    }
    std::string bytes(static_cast<std::size_t>(std::min(size.QuadPart, MAX_FILE_BYTES)), '\0');
    std::size_t have = 0;
    while (have < bytes.size())
    {
        DWORD got = 0;
        if (!::ReadFile(file, &bytes[have], static_cast<DWORD>(bytes.size() - have), &got, nullptr) ||
            got == 0)
        {
            break;
        }
        have += got;
    }
    ::CloseHandle(file);
    bytes.resize(have);
    if (from_end)
    {
        const std::size_t cut = bytes.find('\n');  // the first line is only part of one
        bytes.erase(0, cut == std::string::npos ? bytes.size() : cut + 1);
    }

    const std::wstring text = decode(bytes);
    out.clear();
    severity    before = INFO_LINE;
    std::size_t start  = 0;
    while (start < text.size())
    {
        std::size_t end = text.find(L'\n', start);
        if (end == std::wstring::npos)
        {
            end = text.size();
        }
        std::wstring one = text.substr(start, end - start);
        one.erase(std::remove(one.begin(), one.end(), L'\r'), one.end());
        before = detect(one, before);
        out.push_back({before, std::move(one)});
        start = end + 1;
    }
    return true;
}

void layout()
{
    if (!ui.ready)
    {
        return;
    }
    RECT client{};
    ::GetClientRect(ui.window, &client);
    const int width  = client.right;
    const int title  = px(TITLE_HEIGHT);
    const int bar    = title + px(TOOLBAR_HEIGHT);  // where the headers start
    const int head   = px(HEADER_HEIGHT);
    const int top    = bar + head;
    const int height = std::max(0, static_cast<int>(client.bottom) - top);
    const int split  = px(SPLIT_WIDTH);
    const int least  = px(MIN_PANE_WIDTH);
    ui.chrome_h      = top;

    // The title bar: the look switch on the right.
    const int switch_w = px(46);
    const int switch_h = px(24);
    ::MoveWindow(::GetDlgItem(ui.window, ID_THEME),
        width - px(14) - switch_w,
        (title - switch_h) / 2,
        switch_w,
        switch_h,
        TRUE);

    // The toolbar: toggles on the left, files on the right, the search box takes the rest.
    const int ctl_h = px(CONTROL_HEIGHT);
    const int ctl_y = title + (px(TOOLBAR_HEIGHT) - ctl_h) / 2;
    const int gap   = px(6);
    const auto put  = [&](int id, int x, int w)
    { ::MoveWindow(::GetDlgItem(ui.window, id), x, ctl_y, w, ctl_h, TRUE); };

    using item = std::pair<int, int>;  // control, width

    int left = px(14);
    for (const item& it : {item{ID_INFO, 46}, item{ID_WARN, 50}, item{ID_ERROR, 52}, item{ID_COLORS, 62}})
    {
        put(it.first, left, px(it.second));
        left += px(it.second) + gap;
    }
    int right = width - px(14);
    for (const item& it : {item{ID_CLOSE, 82}, item{ID_RELOAD, 62}, item{ID_OPEN, 92}})
    {
        right -= px(it.second);
        put(it.first, right, px(it.second));
        right -= gap;
    }
    right -= px(8);
    for (const item& it : {item{ID_ONLY, 104}, item{ID_NEXT, 48}, item{ID_PREV, 48}})
    {
        right -= px(it.second);
        put(it.first, right, px(it.second));
        right -= gap;
    }
    const int field_left  = left + px(8);
    const int field_right = std::max(field_left + px(60), right - px(2));
    ui.field              = {field_left, ctl_y, field_right, ctl_y + ctl_h};
    const int inner_h     = px(17);
    ::MoveWindow(ui.search,
        field_left + px(26),
        ctl_y + (ctl_h - inner_h) / 2,
        std::max(px(20), field_right - field_left - px(26) - px(10)),
        inner_h,
        TRUE);

    int live_width = width;
    if (ui.file_open)
    {
        live_width = std::clamp(
            static_cast<int>(width * ui.ratio), least, std::max(least, width - least - split));
    }
    ui.live_width = live_width;
    // A header leaves its last row to the hairline that the window draws under the headers.
    ::MoveWindow(ui.live.header, px(14), bar, std::max(0, live_width - px(14)), head - 1, TRUE);
    ::MoveWindow(ui.live.edit, 0, top, live_width, height, TRUE);

    const int file_at = live_width + split;
    const int show    = ui.file_open ? SW_SHOWNA : SW_HIDE;
    ::ShowWindow(ui.file.header, show);
    ::ShowWindow(ui.file.edit, show);
    if (ui.file_open)
    {
        ::MoveWindow(ui.file.header, file_at + px(14), bar, std::max(0, width - file_at - px(14)), head - 1, TRUE);
        ::MoveWindow(ui.file.edit, file_at, top, width - file_at, height, TRUE);
    }
    ::EnableWindow(ui.reload, ui.file_open);
    ::EnableWindow(ui.close, ui.file_open);
    ::InvalidateRect(ui.window, nullptr, FALSE);
}

void open_file(const std::wstring& path)
{
    std::vector<line> lines;
    bool              from_end = false;
    if (!read_file(path, lines, from_end))
    {
        ::MessageBoxW(ui.window,
            (L"This file cannot be read:\n" + path).c_str(),
            L"XSigma log",
            MB_OK | MB_ICONWARNING);
        return;
    }
    const std::size_t slash = path.find_last_of(L"/\\");
    ui.file.lines           = std::move(lines);
    ui.file.title           = (slash == std::wstring::npos ? path : path.substr(slash + 1)) +
                    (from_end ? L" (its last 8 MB)" : L"");
    ui.file_path = path;
    ui.last_dir  = slash == std::wstring::npos ? L"" : path.substr(0, slash);
    ui.file_open = true;
    ui.active    = &ui.file;
    layout();
    rebuild(ui.file, ui.f.needle.empty() ? jump::automatic : jump::first_hit);
    update_headers();
}

void choose_file()
{
    wchar_t       path[4 * MAX_PATH] = {};
    OPENFILENAMEW options{};
    options.lStructSize = sizeof options;
    options.hwndOwner   = ui.window;
    options.lpstrFilter = L"Log files (*.log;*.txt)\0*.log;*.txt\0All files (*.*)\0*.*\0";
    options.lpstrFile   = path;
    options.nMaxFile    = static_cast<DWORD>(std::size(path));
    options.lpstrTitle  = L"Open a log file beside the live log";
    options.lpstrInitialDir = ui.last_dir.empty() ? nullptr : ui.last_dir.c_str();
    options.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_HIDEREADONLY | OFN_EXPLORER;
    if (::GetOpenFileNameW(&options))
    {
        open_file(path);
    }
}

void close_file()
{
    ui.file_open = false;
    ui.file.lines.clear();
    ui.file.hits.clear();
    ui.active = &ui.live;
    layout();
    update_headers();
}

//---------------------------------------------------------------- the look
// The look the window had last time, else the one of Windows' apps.
bool initial_dark()
{
    DWORD value = 0;
    DWORD size  = sizeof value;
    if (::RegGetValueW(HKEY_CURRENT_USER,
            L"Software\\XSigma\\LogWindow",
            L"Dark",
            RRF_RT_REG_DWORD,
            nullptr,
            &value,
            &size) == ERROR_SUCCESS)
    {
        return value != 0;
    }
    size = sizeof value;
    if (::RegGetValueW(HKEY_CURRENT_USER,
            L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
            L"AppsUseLightTheme",
            RRF_RT_REG_DWORD,
            nullptr,
            &value,
            &size) == ERROR_SUCCESS)
    {
        return value == 0;
    }
    return true;
}

void save_look()
{
    HKEY key = nullptr;
    if (::RegCreateKeyExW(HKEY_CURRENT_USER,
            L"Software\\XSigma\\LogWindow",
            0,
            nullptr,
            0,
            KEY_SET_VALUE,
            nullptr,
            &key,
            nullptr) == ERROR_SUCCESS)
    {
        const DWORD value = ui.dark ? 1 : 0;
        ::RegSetValueExW(key, L"Dark", 0, REG_DWORD, reinterpret_cast<const BYTE*>(&value), sizeof value);
        ::RegCloseKey(key);
    }
}

COLORREF mix(COLORREF a, COLORREF b, int percent);

// Paints what the switch decides: the text displayers and their scroll bars. The rest of the
// window keeps Excel's colors. The lines already in the panes keep their old colors until the
// caller draws them again.
void apply_look()
{
    const palette&       p = look();
    const frame_palette& f = EXCEL_LOOK;
    for (HBRUSH* brush : {&ui.chrome_brush, &ui.field_brush})
    {
        if (*brush != nullptr)
        {
            ::DeleteObject(*brush);
        }
    }
    ui.chrome_brush = ::CreateSolidBrush(f.bar);
    ui.field_brush  = ::CreateSolidBrush(f.field);

    for (pane* one : {&ui.live, &ui.file})
    {
        ::SendMessageW(one->edit, EM_SETBKGNDCOLOR, 0, static_cast<LPARAM>(p.text_bg));
        CHARFORMAT2W format{};
        format.cbSize      = sizeof format;
        format.dwMask      = CFM_COLOR;
        format.crTextColor = p.text;
        ::SendMessageW(one->edit, EM_SETCHARFORMAT, SCF_DEFAULT, reinterpret_cast<LPARAM>(&format));
        ::SetWindowTheme(one->edit, ui.dark ? L"DarkMode_Explorer" : L"Explorer", nullptr);
    }
    const COLORREF rim = mix(f.title, RGB(0, 0, 0), 20);  // a darker green around the window
    ::DwmSetWindowAttribute(ui.window, 34 /* DWMWA_BORDER_COLOR */, &rim, sizeof rim);
    ::RedrawWindow(ui.window, nullptr, nullptr, RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN);
}

//---------------------------------------------------------------- drawing
Gdiplus::Color gp(COLORREF c, BYTE alpha = 255)
{
    return Gdiplus::Color(alpha, GetRValue(c), GetGValue(c), GetBValue(c));
}

// `percent` of b over a.
COLORREF mix(COLORREF a, COLORREF b, int percent)
{
    const auto one = [&](BYTE x, BYTE y) { return static_cast<BYTE>((x * (100 - percent) + y * percent) / 100); };
    return RGB(one(GetRValue(a), GetRValue(b)), one(GetGValue(a), GetGValue(b)), one(GetBValue(a), GetBValue(b)));
}

void round_path(Gdiplus::GraphicsPath& path, const Gdiplus::RectF& r, float radius)
{
    const float d = std::min(radius * 2.0f, std::min(r.Width, r.Height));
    path.AddArc(r.X, r.Y, d, d, 180, 90);
    path.AddArc(r.X + r.Width - d, r.Y, d, d, 270, 90);
    path.AddArc(r.X + r.Width - d, r.Y + r.Height - d, d, d, 0, 90);
    path.AddArc(r.X, r.Y + r.Height - d, d, d, 90, 90);
    path.CloseFigure();
}

void fill_round(Gdiplus::Graphics& g, Gdiplus::RectF r, float radius, COLORREF fill, const COLORREF* edge)
{
    if (edge != nullptr)
    {
        r = Gdiplus::RectF(r.X + 0.5f, r.Y + 0.5f, r.Width - 1.0f, r.Height - 1.0f);
    }
    Gdiplus::GraphicsPath path;
    round_path(path, r, radius);
    const Gdiplus::SolidBrush brush(gp(fill));
    g.FillPath(&brush, &path);
    if (edge != nullptr)
    {
        const Gdiplus::Pen pen(gp(*edge), 1.0f);
        g.DrawPath(&pen, &path);
    }
}

bool is_toggle(int id)
{
    return id == ID_INFO || id == ID_WARN || id == ID_ERROR || id == ID_COLORS || id == ID_ONLY;
}

// The switch between the white and the black text displayer: a pill on the title bar whose knob
// shows the sun or the moon.
void draw_switch(HDC dc, int w, int h)
{
    {
        Gdiplus::Graphics g(dc);
        g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
        const COLORREF track = ui.dark ? RGB(28, 28, 30) : RGB(222, 238, 229);
        fill_round(g, Gdiplus::RectF(0, 0, static_cast<float>(w), static_cast<float>(h)), h / 2.0f, track, nullptr);
        const float pad  = static_cast<float>(px(2));
        const float size = h - 2 * pad;
        const float x    = ui.dark ? w - pad - size : pad;
        const Gdiplus::SolidBrush shade(Gdiplus::Color(40, 0, 0, 0));
        g.FillEllipse(&shade, x, pad + 1.0f, size, size);
        const Gdiplus::SolidBrush knob(ui.dark ? Gdiplus::Color(255, 236, 236, 240) : Gdiplus::Color(255, 255, 255, 255));
        g.FillEllipse(&knob, x, pad, size, size);
    }
    const int    size = h - 2 * px(2);
    RECT         at   = {ui.dark ? w - px(2) - size : px(2), px(2), 0, h - px(2)};
    at.right          = at.left + size;
    const HGDIOBJ old = ::SelectObject(dc, ui.symbols);
    ::SetBkMode(dc, TRANSPARENT);
    ::SetTextColor(dc, ui.dark ? RGB(60, 60, 110) : RGB(255, 149, 0));
    static constexpr wchar_t MOON[] = {0x263E, 0};  // by code point: no dependence on the source's encoding
    static constexpr wchar_t SUN[]  = {0x2600, 0};
    ::DrawTextW(dc, ui.dark ? MOON : SUN, -1, &at, DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX);
    ::SelectObject(dc, old);
}

// A control of the toolbar: a pill when it toggles, else a rounded button.
void draw_button(const DRAWITEMSTRUCT& d)
{
    const frame_palette& p   = EXCEL_LOOK;
    const int            id  = static_cast<int>(d.CtlID);
    const int            w   = d.rcItem.right - d.rcItem.left;
    const int            h   = d.rcItem.bottom - d.rcItem.top;
    const HDC            mem = ::CreateCompatibleDC(d.hDC);
    const HBITMAP        bmp = ::CreateCompatibleBitmap(d.hDC, w, h);
    const HGDIOBJ        old = ::SelectObject(mem, bmp);
    const RECT           all = {0, 0, w, h};
    {
        // Behind the rounded corners: the title bar for the switch, else the toolbar.
        const HBRUSH behind = ::CreateSolidBrush(id == ID_THEME ? (ui.in_front ? p.title : p.title_inactive) : p.bar);
        ::FillRect(mem, &all, behind);
        ::DeleteObject(behind);
    }

    const bool pressed  = (d.itemState & ODS_SELECTED) != 0;
    const bool disabled = (d.itemState & ODS_DISABLED) != 0;
    if (id == ID_THEME)
    {
        draw_switch(mem, w, h);
    }
    else
    {
        const bool toggle = is_toggle(id);
        const bool on     = toggle && ui.on[id];
        COLORREF   fill   = on ? p.accent : toggle ? p.chip_off : p.button;
        COLORREF   ink    = on ? RGB(255, 255, 255) : p.text;
        if (pressed)
        {
            fill = on ? mix(fill, RGB(0, 0, 0), 18) : mix(fill, p.text, 14);
        }
        if (disabled)
        {
            ink = mix(p.dim, p.bar, 35);
        }
        {
            Gdiplus::Graphics g(mem);
            g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
            const Gdiplus::RectF box(0, 0, static_cast<float>(w), static_cast<float>(h));
            fill_round(g, box, toggle ? h / 2.0f : static_cast<float>(px(6)), fill, toggle ? nullptr : &p.button_edge);
            if ((d.itemState & ODS_FOCUS) != 0 && (d.itemState & ODS_NOFOCUSRECT) == 0)
            {
                const Gdiplus::RectF ring(1.0f, 1.0f, w - 2.0f, h - 2.0f);
                Gdiplus::GraphicsPath path;
                round_path(path, ring, toggle ? h / 2.0f : static_cast<float>(px(6)));
                const Gdiplus::Pen pen(gp(p.accent, 190), 2.0f);
                g.DrawPath(&pen, &path);
            }
        }
        wchar_t text[64] = {};
        ::GetWindowTextW(d.hwndItem, text, static_cast<int>(std::size(text)));
        RECT          at  = all;
        const HGDIOBJ was = ::SelectObject(mem, ui.gui);
        ::SetBkMode(mem, TRANSPARENT);
        ::SetTextColor(mem, ink);
        ::DrawTextW(mem, text, -1, &at, DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX);
        ::SelectObject(mem, was);
    }
    ::BitBlt(d.hDC, d.rcItem.left, d.rcItem.top, w, h, mem, 0, 0, SRCCOPY);
    ::SelectObject(mem, old);
    ::DeleteObject(bmp);
    ::DeleteDC(mem);
}

// The traffic lights: where each is, and which one a point is on (or -1).
Gdiplus::PointF light_center(int index)
{
    return Gdiplus::PointF(static_cast<float>(px(20) + index * px(20)), px(TITLE_HEIGHT) / 2.0f);
}

int light_at(int x, int y)
{
    for (int i = 0; i < 3; ++i)
    {
        const Gdiplus::PointF c = light_center(i);
        const float           r = static_cast<float>(px(9));
        if ((x - c.X) * (x - c.X) + (y - c.Y) * (y - c.Y) <= r * r)
        {
            return i;
        }
    }
    return -1;
}

void paint_lights(Gdiplus::Graphics& g)
{
    const frame_palette& p    = EXCEL_LOOK;
    const COLORREF   lit[3]   = {RGB(255, 95, 87), RGB(254, 188, 46), RGB(40, 200, 64)};
    const COLORREF   glyph[3] = {RGB(100, 0, 0), RGB(110, 70, 0), RGB(0, 80, 10)};
    const float      radius   = static_cast<float>(px(6));
    for (int i = 0; i < 3; ++i)
    {
        const Gdiplus::PointF c = light_center(i);
        COLORREF              fill = ui.in_front ? lit[i] : p.light_off;
        if (ui.light_press == i)
        {
            fill = mix(fill, RGB(0, 0, 0), 22);
        }
        const Gdiplus::SolidBrush brush(gp(fill));
        g.FillEllipse(&brush, c.X - radius, c.Y - radius, radius * 2, radius * 2);
        const Gdiplus::Pen rim(Gdiplus::Color(55, 0, 0, 0), 1.0f);
        g.DrawEllipse(&rim, c.X - radius + 0.5f, c.Y - radius + 0.5f, radius * 2 - 1, radius * 2 - 1);
        if (!ui.lights_hover)
        {
            continue;
        }
        Gdiplus::Pen mark(gp(glyph[i], 220), 1.4f * static_cast<float>(ui.scale));
        mark.SetStartCap(Gdiplus::LineCapRound);
        mark.SetEndCap(Gdiplus::LineCapRound);
        const float a = 2.6f * static_cast<float>(ui.scale);
        if (i == 0)
        {
            g.DrawLine(&mark, c.X - a, c.Y - a, c.X + a, c.Y + a);
            g.DrawLine(&mark, c.X - a, c.Y + a, c.X + a, c.Y - a);
        }
        else if (i == 1)
        {
            g.DrawLine(&mark, c.X - a - 0.5f, c.Y, c.X + a + 0.5f, c.Y);
        }
        else
        {
            g.DrawLine(&mark, c.X - a, c.Y, c.X + a, c.Y);
            g.DrawLine(&mark, c.X, c.Y - a, c.X, c.Y + a);
        }
    }
}

// The whole of the window that is not a child: title bar, toolbar, the box around the search text,
// the rule under the headers and the bar between the panes.
void paint_window(HWND window)
{
    PAINTSTRUCT ps{};
    const HDC   dc = ::BeginPaint(window, &ps);
    RECT        client{};
    ::GetClientRect(window, &client);
    const int      w   = client.right;
    const int      h   = client.bottom;
    const frame_palette& p   = EXCEL_LOOK;
    const HDC            mem = ::CreateCompatibleDC(dc);
    const HBITMAP        bmp = ::CreateCompatibleBitmap(dc, std::max(w, 1), std::max(h, 1));
    const HGDIOBJ        old = ::SelectObject(mem, bmp);
    ::FillRect(mem, &client, ui.chrome_brush);
    {
        const HBRUSH title = ::CreateSolidBrush(ui.in_front ? p.title : p.title_inactive);
        const RECT   bar   = {0, 0, w, px(TITLE_HEIGHT)};
        ::FillRect(mem, &bar, title);
        ::DeleteObject(title);
    }

    if (ui.chrome_h > 0)
    {
        const HBRUSH rule = ::CreateSolidBrush(p.hairline);
        const RECT   line = {0, ui.chrome_h - 1, w, ui.chrome_h};
        ::FillRect(mem, &line, rule);
        ::DeleteObject(rule);
    }
    {
        Gdiplus::Graphics g(mem);
        g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
        paint_lights(g);

        const RECT& f = ui.field;
        if (f.right > f.left)
        {
            const Gdiplus::RectF box(static_cast<float>(f.left),
                static_cast<float>(f.top),
                static_cast<float>(f.right - f.left),
                static_cast<float>(f.bottom - f.top));
            fill_round(g, box, static_cast<float>(px(6)), p.field, &p.field_edge);

            // The magnifier.
            const float s  = static_cast<float>(ui.scale);
            const float cx = f.left + 9.0f * s;
            const float cy = (f.top + f.bottom) / 2.0f - 1.0f * s;
            Gdiplus::Pen glass(gp(p.dim), 1.4f * s);
            glass.SetEndCap(Gdiplus::LineCapRound);
            g.DrawEllipse(&glass, cx, cy - 4.5f * s, 9.0f * s, 9.0f * s);
            g.DrawLine(&glass, cx + 7.8f * s, cy + 3.3f * s, cx + 11.0f * s, cy + 6.5f * s);
        }
    }

    RECT       at   = {px(86), 0, w - px(86), px(TITLE_HEIGHT)};
    const HGDIOBJ was = ::SelectObject(mem, ui.title_font);
    ::SetBkMode(mem, TRANSPARENT);
    ::SetTextColor(mem, ui.in_front ? p.title_text : mix(p.title_text, p.title_inactive, 30));
    ::DrawTextW(mem, L"XSigma log", -1, &at, DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS | DT_NOPREFIX);
    ::SelectObject(mem, was);

    // What the switch on the right of the title bar changes.
    RECT label = {w - px(14) - px(46) - px(8) - px(130), 0, w - px(14) - px(46) - px(8), px(TITLE_HEIGHT)};
    ::SelectObject(mem, ui.gui);
    ::SetTextColor(mem, mix(p.title_text, p.title, 15));
    ::DrawTextW(mem, L"Text background", -1, &label, DT_RIGHT | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX);
    ::SelectObject(mem, was);

    ::BitBlt(dc, 0, 0, w, h, mem, 0, 0, SRCCOPY);
    ::SelectObject(mem, old);
    ::DeleteObject(bmp);
    ::DeleteDC(mem);
    ::EndPaint(window, &ps);
}

//---------------------------------------------------------------- the window
// On top of the other windows once, without taking the keyboard from Excel.
void bring_up(HWND window)
{
    ::ShowWindow(window, ::IsIconic(window) ? SW_RESTORE : SW_SHOWNOACTIVATE);
    constexpr UINT keep = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE;
    ::SetWindowPos(window, HWND_TOPMOST, 0, 0, 0, 0, keep);
    ::SetWindowPos(window, HWND_NOTOPMOST, 0, 0, 0, 0, keep);
}

// Draws the live lines that came since the last time, all in one go.
void flush_live()
{
    ::KillTimer(ui.window, TIMER_FLUSH);
    ui.flush_waits = false;
    pane& p        = ui.live;
    if (p.rendered >= p.lines.size())
    {
        return;
    }
    // A reader who scrolled up stays where they are.
    const bool follow = at_bottom(p.edit);
    POINT      place{};
    ::SendMessageW(p.edit, EM_GETSCROLLPOS, 0, reinterpret_cast<LPARAM>(&place));
    ::SendMessageW(p.edit, WM_SETREDRAW, FALSE, 0);  // drawn once, when all the lines are in
    {
        writer w(p);
        for (std::size_t i = p.rendered; i < p.lines.size(); ++i)
        {
            w.add(p.lines[i]);
        }
    }
    p.rendered = p.lines.size();
    if (follow)
    {
        ::SendMessageW(p.edit, WM_VSCROLL, SB_BOTTOM, 0);
    }
    else
    {
        ::SendMessageW(p.edit, EM_SETSCROLLPOS, 0, reinterpret_cast<LPARAM>(&place));
    }
    ::SendMessageW(p.edit, WM_SETREDRAW, TRUE, 0);
    ::InvalidateRect(p.edit, nullptr, TRUE);
    update_header(p);
}

// A line from an add-in or its libraries, for the live pane. The caller waits for this, so it
// only stores the line: a timer draws the lines that came meanwhile.
void add_live(severity kind, std::wstring text)
{
    while (!text.empty() && (text.back() == L'\n' || text.back() == L'\r'))
    {
        text.pop_back();
    }
    text.erase(std::remove(text.begin(), text.end(), L'\r'), text.end());

    pane& p = ui.live;
    p.chars += text.size() + 1;
    p.lines.push_back({kind, std::move(text)});
    if (p.chars > MAX_TEXT)  // the older half goes
    {
        p.lines.erase(p.lines.begin(), p.lines.begin() + static_cast<std::ptrdiff_t>(p.lines.size() / 2));
        p.chars = 0;
        for (const line& l : p.lines)
        {
            p.chars += l.text.size() + 1;
        }
        rebuild(p, jump::automatic);
    }
    else if (!ui.flush_waits)
    {
        ui.flush_waits = true;
        ::SetTimer(ui.window, TIMER_FLUSH, 30, nullptr);
    }
}

LRESULT CALLBACK window_proc(HWND window, UINT message, WPARAM w, LPARAM l)
{
    switch (message)
    {
    case WM_ERASEBKGND:
        return 1;  // paint_window draws it all, in one go
    case WM_PAINT:
        if (ui.ready)
        {
            paint_window(window);
            return 0;
        }
        break;
    case WM_NCCALCSIZE:  // no frame of Windows: the window draws its own title bar
        if (w != 0)
        {
            if (::IsZoomed(window))  // a maximized window overhangs the screen by its frame
            {
                auto& rect = reinterpret_cast<NCCALCSIZE_PARAMS*>(l)->rgrc[0];
                const int pad = ::GetSystemMetrics(SM_CXPADDEDBORDER);
                rect.left += ::GetSystemMetrics(SM_CXFRAME) + pad;
                rect.right -= ::GetSystemMetrics(SM_CXFRAME) + pad;
                rect.top += ::GetSystemMetrics(SM_CYFRAME) + pad;
                rect.bottom -= ::GetSystemMetrics(SM_CYFRAME) + pad;
            }
            return 0;
        }
        break;
    case WM_SIZE:  // toolbar, headers and panes follow the new size of the window
        if (w != SIZE_MINIMIZED)
        {
            layout();
        }
        return 0;
    case WM_NCACTIVATE:
        ui.in_front = w != 0;
        ::InvalidateRect(window, nullptr, FALSE);
        return ::DefWindowProcW(window, message, w, -1);  // -1: do not draw a frame
    case WM_NCHITTEST:
    {
        POINT at{static_cast<short>(LOWORD(l)), static_cast<short>(HIWORD(l))};
        ::ScreenToClient(window, &at);
        RECT client{};
        ::GetClientRect(window, &client);
        if (!::IsZoomed(window))  // the grips to resize, as the frame is not drawn
        {
            const int  grip   = px(EDGE_WIDTH);
            const bool left   = at.x < grip;
            const bool right  = at.x >= client.right - grip;
            const bool top    = at.y < grip;
            const bool bottom = at.y >= client.bottom - grip;
            if (top && left) return HTTOPLEFT;
            if (top && right) return HTTOPRIGHT;
            if (bottom && left) return HTBOTTOMLEFT;
            if (bottom && right) return HTBOTTOMRIGHT;
            if (left) return HTLEFT;
            if (right) return HTRIGHT;
            if (top) return HTTOP;
            if (bottom) return HTBOTTOM;
        }
        if (ui.ready && at.y < px(TITLE_HEIGHT) && light_at(at.x, at.y) < 0)
        {
            return HTCAPTION;  // drag the window by its title bar
        }
        return HTCLIENT;
    }
    case WM_CTLCOLORSTATIC:  // the headers
    {
        const frame_palette& p = EXCEL_LOOK;
        if (ui.chrome_brush == nullptr)
        {
            break;
        }
        const HWND header = reinterpret_cast<HWND>(l);
        ::SetTextColor(reinterpret_cast<HDC>(w), ui.active->header == header ? p.text : p.dim);
        ::SetBkColor(reinterpret_cast<HDC>(w), p.bar);
        return reinterpret_cast<LRESULT>(ui.chrome_brush);
    }
    case WM_CTLCOLOREDIT:  // the search text, inside the box that the window draws
    {
        const frame_palette& p = EXCEL_LOOK;
        if (ui.field_brush == nullptr)
        {
            break;
        }
        ::SetTextColor(reinterpret_cast<HDC>(w), p.text);
        ::SetBkColor(reinterpret_cast<HDC>(w), p.field);
        return reinterpret_cast<LRESULT>(ui.field_brush);
    }
    case WM_DRAWITEM:
        if (w != 0 && ui.chrome_brush != nullptr)
        {
            draw_button(*reinterpret_cast<const DRAWITEMSTRUCT*>(l));
            return TRUE;
        }
        break;
    case WM_GETMINMAXINFO:
        reinterpret_cast<MINMAXINFO*>(l)->ptMinTrackSize = {px(900), px(260)};
        return 0;
    case WM_CLOSE:
        ::ShowWindow(window, SW_HIDE);  // it goes on collecting
        return 0;
    case SHOW_MESSAGE:
        bring_up(window);
        return 0;
    case WM_COMMAND:
        switch (LOWORD(w))
        {
        case ID_INFO:
        case ID_WARN:
        case ID_ERROR:
        case ID_COLORS:
        case ID_ONLY:
            if (HIWORD(w) == BN_CLICKED || HIWORD(w) == BN_DOUBLECLICKED)
            {
                ui.on[LOWORD(w)] = !ui.on[LOWORD(w)];
                ::InvalidateRect(reinterpret_cast<HWND>(l), nullptr, FALSE);
                apply(false);
            }
            return 0;
        case ID_THEME:
            if (HIWORD(w) == BN_CLICKED || HIWORD(w) == BN_DOUBLECLICKED)
            {
                ui.dark = !ui.dark;
                save_look();
                apply_look();
                apply(false);  // the lines are drawn again, in the colors of the new look
            }
            return 0;
        case ID_SEARCH:
            if (HIWORD(w) == EN_CHANGE && ui.ready)
            {
                ui.search_pending = true;
                ::SetTimer(window, TIMER_SEARCH, 250, nullptr);
            }
            return 0;
        case ID_PREV:
            step(-1);
            return 0;
        case ID_NEXT:
            step(1);
            return 0;
        case ID_OPEN:
            choose_file();
            return 0;
        case ID_RELOAD:
            if (ui.file_open)
            {
                open_file(ui.file_path);
                rebuild(ui.file, jump::bottom);  // a log that goes on grows at its end
            }
            return 0;
        case ID_CLOSE:
            close_file();
            return 0;
        default:
            break;
        }
        break;
    case WM_TIMER:
        if (w == TIMER_SEARCH)
        {
            apply(true);
        }
        else if (w == TIMER_FLUSH)
        {
            flush_live();
        }
        return 0;
    case WM_PARENTNOTIFY:  // a click in a pane makes it the one the search steps through
        if (LOWORD(w) == WM_LBUTTONDOWN && ui.ready)
        {
            const POINT at{static_cast<short>(LOWORD(l)), static_cast<short>(HIWORD(l))};
            const HWND  child = ::ChildWindowFromPoint(window, at);
            if (child == ui.live.edit || (ui.file_open && child == ui.file.edit))
            {
                ui.active = child == ui.live.edit ? &ui.live : &ui.file;
                update_headers();
            }
        }
        break;
    case WM_SETCURSOR:
        if (ui.file_open && LOWORD(l) == HTCLIENT)
        {
            POINT at{};
            ::GetCursorPos(&at);
            ::ScreenToClient(window, &at);
            if (at.x >= ui.live_width && at.x < ui.live_width + px(SPLIT_WIDTH) &&
                at.y >= ui.chrome_h)
            {
                ::SetCursor(::LoadCursorW(nullptr, MAKEINTRESOURCEW(32644)));  // left and right
                return TRUE;
            }
        }
        break;
    case WM_LBUTTONDOWN:
    {
        const int x     = static_cast<short>(LOWORD(l));
        const int y     = static_cast<short>(HIWORD(l));
        const int light = light_at(x, y);
        if (light >= 0)  // a traffic light is pressed; it acts when let go over itself
        {
            ui.light_press = light;
            ::SetCapture(window);
            ::InvalidateRect(window, nullptr, FALSE);
        }
        else if (ui.file_open && y >= ui.chrome_h && x >= ui.live_width &&
                 x < ui.live_width + px(SPLIT_WIDTH))
        {
            ui.dragging = true;
            ::SetCapture(window);
        }
        return 0;
    }
    case WM_MOUSEMOVE:
    {
        const int x = static_cast<short>(LOWORD(l));
        const int y = static_cast<short>(HIWORD(l));
        if (ui.dragging)
        {
            RECT client{};
            ::GetClientRect(window, &client);
            if (client.right > 0)
            {
                ui.ratio = std::clamp(static_cast<double>(x) / client.right, 0.1, 0.9);
                layout();
            }
        }
        // The three lights show their signs while the pointer is on them.
        const bool over = x >= px(6) && x < px(74) && std::abs(y - px(TITLE_HEIGHT) / 2) < px(11);
        if (over != ui.lights_hover)
        {
            ui.lights_hover = over;
            ::InvalidateRect(window, nullptr, FALSE);
        }
        if (over && !ui.tracking)
        {
            TRACKMOUSEEVENT track{sizeof track, TME_LEAVE, window, 0};
            ui.tracking = ::TrackMouseEvent(&track) != FALSE;
        }
        return 0;
    }
    case WM_MOUSELEAVE:
        ui.tracking = false;
        if (ui.lights_hover)
        {
            ui.lights_hover = false;
            ::InvalidateRect(window, nullptr, FALSE);
        }
        return 0;
    case WM_LBUTTONUP:
        if (ui.dragging)
        {
            ui.dragging = false;
            ::ReleaseCapture();
        }
        if (ui.light_press >= 0)
        {
            const int pressed = ui.light_press;
            ui.light_press    = -1;
            ::ReleaseCapture();
            ::InvalidateRect(window, nullptr, FALSE);
            if (light_at(static_cast<short>(LOWORD(l)), static_cast<short>(HIWORD(l))) == pressed)
            {
                if (pressed == 0)
                {
                    ::ShowWindow(window, SW_HIDE);  // it goes on collecting
                }
                else if (pressed == 1)
                {
                    ::ShowWindow(window, SW_MINIMIZE);
                }
                else
                {
                    ::ShowWindow(window, ::IsZoomed(window) ? SW_RESTORE : SW_MAXIMIZE);
                }
            }
        }
        return 0;
    case WM_COPYDATA:
    {
        const auto&     data = *reinterpret_cast<const COPYDATASTRUCT*>(l);
        const ULONG_PTR kind = data.dwData - LINE_MESSAGE;
        if (kind > ERROR_LINE || !ui.ready)
        {
            break;
        }
        add_live(static_cast<severity>(kind),
            std::wstring(static_cast<const wchar_t*>(data.lpData), data.cbData / sizeof(wchar_t)));
        return TRUE;
    }
    default:
        break;
    }
    return ::DefWindowProcW(window, message, w, l);
}

// A control of the toolbar; `layout` puts it where it goes.
HWND make(HINSTANCE module, const wchar_t* type, const wchar_t* text, DWORD style, int id)
{
    const HWND control = ::CreateWindowExW(0,
        type,
        text,
        WS_CHILD | WS_VISIBLE | style,
        0,
        0,
        0,
        0,
        ui.window,
        reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)),
        module,
        nullptr);
    ::SendMessageW(control, WM_SETFONT, reinterpret_cast<WPARAM>(ui.gui), FALSE);
    return control;
}

HWND make_text(HINSTANCE module, HFONT mono, const HFONT gui, pane& p)
{
    p.header = ::CreateWindowExW(0,
        L"STATIC",
        L"",
        WS_CHILD | WS_VISIBLE | SS_LEFT | SS_NOPREFIX | SS_ENDELLIPSIS,
        0,
        0,
        0,
        0,
        ui.window,
        nullptr,
        module,
        nullptr);
    ::SendMessageW(p.header, WM_SETFONT, reinterpret_cast<WPARAM>(gui), FALSE);
    p.edit = ::CreateWindowExW(0,
        MSFTEDIT_CLASS,
        L"",
        WS_CHILD | WS_VISIBLE | WS_VSCROLL | ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL |
            ES_NOHIDESEL,  // no horizontal scrolling: long lines wrap
        0,
        0,
        0,
        0,
        ui.window,
        nullptr,
        module,
        nullptr);
    ::SendMessageW(p.edit, EM_EXLIMITTEXT, 0, 4 * MAX_TEXT);
    ::SendMessageW(p.edit, EM_SETUNDOLIMIT, 0, 0);  // read only: nothing to undo, and it costs
    ::SendMessageW(p.edit, WM_SETFONT, reinterpret_cast<WPARAM>(mono), FALSE);
    // Some air between the edge of the window and the text.
    ::SendMessageW(p.edit,
        EM_SETMARGINS,
        EC_LEFTMARGIN | EC_RIGHTMARGIN,
        MAKELONG(px(14), px(10)));
    return p.edit;
}

void run_window(HINSTANCE module, HANDLE ready)
{
    ::LoadLibraryW(L"Msftedit.dll");  // the rich edit control
    WNDCLASSW type{};
    type.lpfnWndProc   = window_proc;
    type.hInstance     = module;
    type.style         = CS_HREDRAW | CS_VREDRAW;
    type.hCursor       = ::LoadCursorW(nullptr, MAKEINTRESOURCEW(32512));  // the arrow
    type.hbrBackground = nullptr;  // paint_window draws everything
    type.lpszClassName = WINDOW_CLASS;
    ::RegisterClassW(&type);

    Gdiplus::GdiplusStartupInput startup;
    ULONG_PTR                    gdiplus = 0;
    Gdiplus::GdiplusStartup(&gdiplus, &startup, nullptr);

    if (const HDC screen_dc = ::GetDC(nullptr))
    {
        ui.scale = ::GetDeviceCaps(screen_dc, LOGPIXELSX) / 96.0;
        ::ReleaseDC(nullptr, screen_dc);
    }
    RECT screen{};
    ::SystemParametersInfoW(SPI_GETWORKAREA, 0, &screen, 0);
    const int width  = std::min(px(1100), static_cast<int>(screen.right - screen.left));
    const int height = px(420);

    ui.dark = initial_dark();
    for (const int id : {ID_INFO, ID_WARN, ID_ERROR, ID_COLORS})
    {
        ui.on[id] = true;
    }
    const auto font = [](int size, int weight, const wchar_t* face, DWORD pitch)
    {
        return ::CreateFontW(-px(size),
            0,
            0,
            0,
            weight,
            FALSE,
            FALSE,
            FALSE,
            DEFAULT_CHARSET,
            OUT_DEFAULT_PRECIS,
            CLIP_DEFAULT_PRECIS,
            CLEARTYPE_QUALITY,
            pitch,
            face);
    };
    ui.gui        = font(12, FW_NORMAL, L"Segoe UI", DEFAULT_PITCH);
    ui.title_font = font(13, FW_SEMIBOLD, L"Segoe UI", DEFAULT_PITCH);
    ui.symbols    = font(13, FW_NORMAL, L"Segoe UI Symbol", DEFAULT_PITCH);

    // No frame of Windows: the title bar with its traffic lights is drawn by the window itself.
    ui.window = ::CreateWindowExW(WS_EX_APPWINDOW,
        WINDOW_CLASS,
        L"XSigma log",
        WS_POPUP | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_CLIPCHILDREN,
        screen.right - width,
        screen.bottom - height,
        width,
        height,
        nullptr,
        nullptr,
        module,
        nullptr);
    const DWORD round = 2;  // DWMWCP_ROUND: the rounded corners of Windows 11, else ignored
    ::DwmSetWindowAttribute(ui.window, 33 /* DWMWA_WINDOW_CORNER_PREFERENCE */, &round, sizeof round);
    ::SetWindowPos(ui.window,
        nullptr,
        0,
        0,
        0,
        0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);

    // The toolbar: what to show, what to look for, and a file to read beside the live log.
    const HFONT gui = ui.gui;
    const DWORD tab = BS_OWNERDRAW | WS_TABSTOP;  // drawn by draw_button
    make(module, L"BUTTON", L"Info", tab, ID_INFO);
    make(module, L"BUTTON", L"Warn", tab, ID_WARN);
    make(module, L"BUTTON", L"Error", tab, ID_ERROR);
    make(module, L"BUTTON", L"Colors", tab, ID_COLORS);
    ui.search = make(module, L"EDIT", L"", ES_AUTOHSCROLL | WS_TABSTOP, ID_SEARCH);
    ::SendMessageW(ui.search, 0x1501 /* EM_SETCUEBANNER */, TRUE, reinterpret_cast<LPARAM>(L"Search"));
    make(module, L"BUTTON", L"Prev", tab, ID_PREV);
    make(module, L"BUTTON", L"Next", tab, ID_NEXT);
    make(module, L"BUTTON", L"Only matches", tab, ID_ONLY);
    make(module, L"BUTTON", L"Open file...", tab, ID_OPEN);
    ui.reload = make(module, L"BUTTON", L"Reload", tab, ID_RELOAD);
    ui.close  = make(module, L"BUTTON", L"Close file", tab, ID_CLOSE);
    make(module, L"BUTTON", L"Theme", tab, ID_THEME);  // white or black text displayer

    const HFONT mono = ::CreateFontW(-px(13),
        0,
        0,
        0,
        FW_NORMAL,
        FALSE,
        FALSE,
        FALSE,
        DEFAULT_CHARSET,
        OUT_DEFAULT_PRECIS,
        CLIP_DEFAULT_PRECIS,
        CLEARTYPE_QUALITY,
        FIXED_PITCH,
        L"Consolas");
    make_text(module, mono, gui, ui.live);
    make_text(module, mono, gui, ui.file);
    ui.live.title = L"Live log";
    apply_look();
    ui.ready = true;
    layout();
    update_headers();
    bring_up(ui.window);
    ::SetEvent(ready);

    MSG message{};
    while (::GetMessageW(&message, nullptr, 0, 0) > 0)
    {
        if (message.message == WM_KEYDOWN)
        {
            const bool control = ::GetKeyState(VK_CONTROL) < 0;
            if (message.wParam == VK_F3 || (message.wParam == VK_RETURN && message.hwnd == ui.search))
            {
                step(::GetKeyState(VK_SHIFT) < 0 ? -1 : 1);  // Enter or F3: next; with Shift, previous
                continue;
            }
            if (control && message.wParam == 'F')
            {
                ::SetFocus(ui.search);
                ::SendMessageW(ui.search, EM_SETSEL, 0, -1);
                continue;
            }
        }
        if (!::IsDialogMessageW(ui.window, &message))  // Tab moves between the toolbar's controls
        {
            ::TranslateMessage(&message);
            ::DispatchMessageW(&message);
        }
    }
    Gdiplus::GdiplusShutdown(gdiplus);
}

// The window has a thread of its own, so it stays live while Excel calculates, and the
// threads that calculate can write to it without waiting for Excel's main thread.
void open_window()
{
    if (log_window() != nullptr)
    {
        return;
    }
    // That thread runs this add-in's code until Excel ends: the add-in must stay loaded.
    HMODULE module = nullptr;
    if (!::GetModuleHandleExW(
            GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
            reinterpret_cast<LPCWSTR>(&window_proc),
            &module))
    {
        return;
    }
    const HANDLE ready = ::CreateEventW(nullptr, TRUE, FALSE, nullptr);
    if (ready == nullptr)
    {
        return;
    }
    std::thread(run_window, module, ready).detach();
    ::WaitForSingleObject(ready, INFINITE);
    ::CloseHandle(ready);
}

//---------------------------------------------------------------- on any thread
std::wstring widen(const std::string& s)
{
    const int    size = static_cast<int>(s.size());
    std::wstring out(
        static_cast<std::size_t>(::MultiByteToWideChar(CP_UTF8, 0, s.data(), size, nullptr, 0)),
        L'\0');
    ::MultiByteToWideChar(CP_UTF8, 0, s.data(), size, out.data(), static_cast<int>(out.size()));
    return out;
}

void send(severity kind, const std::string& message)
{
    const char* addin  = addin_name.load();
    const HWND  window = log_window();
    if (addin == nullptr || window == nullptr)
    {
        return;
    }
    SYSTEMTIME now{};
    ::GetLocalTime(&now);
    static constexpr const char* names[] = {"INFO ", "WARN ", "ERROR"};
    char                         start[64];
    std::snprintf(start,
        sizeof start,
        "%02d:%02d:%02d.%03d  %s  [",
        now.wHour,
        now.wMinute,
        now.wSecond,
        now.wMilliseconds,
        names[kind]);
    std::wstring   line = widen(start + std::string(addin) + "] " + message + "\n");
    COPYDATASTRUCT data{};
    data.dwData = LINE_MESSAGE + kind;
    data.cbData = static_cast<DWORD>(line.size() * sizeof(wchar_t));
    data.lpData = line.data();
    DWORD_PTR done = 0;
    ::SendMessageTimeoutW(window,
        WM_COPYDATA,
        0,
        reinterpret_cast<LPARAM>(&data),
        SMTO_BLOCK | SMTO_ABORTIFHUNG,
        1000,
        &done);
}

#if defined(XSIGMA_XLL_LOGGING)
using verbosity = logging::logger_verbosity_enum;

// Everything this add-in's Logging says, its own messages included.
void on_message(void*, const logging::logger::Message& m)
{
    const severity kind = m.verbosity <= verbosity::VERBOSITY_ERROR     ? ERROR_LINE
                          : m.verbosity == verbosity::VERBOSITY_WARNING ? WARNING_LINE
                                                                        : INFO_LINE;
    std::string    text = m.indentation + m.prefix + m.message;
    if (m.line != 0)
    {
        const std::size_t slash = m.filename.find_last_of("/\\");
        text += "  (" + m.filename.substr(slash == std::string::npos ? 0 : slash + 1) + ":" +
                std::to_string(m.line) + ")";
    }
    send(kind, text);
}
#endif
}  // namespace

void open_log(const char* addin)
{
    // Only Excel exports this: a test host that loads the add-in gets no window.
    if (::GetProcAddress(::GetModuleHandleW(nullptr), "MdCallBack12") == nullptr)
    {
        return;
    }
    open_window();
    addin_name = addin;
#if defined(XSIGMA_XLL_LOGGING)
    logging::logger::add_callback(
        "xsigma_xll.log_window", on_message, nullptr, verbosity::VERBOSITY_MAX);
#endif
}

void show_log()
{
    if (const HWND window = log_window())
    {
        ::PostMessageW(window, SHOW_MESSAGE, 0, 0);
    }
}

void write_log(bool error, const std::string& text)
{
    if (addin_name.load() == nullptr)
    {
        return;
    }
#if defined(XSIGMA_XLL_LOGGING)
    // Through Logging, so that its file sinks get the message too. Line 0: no source to show.
    logging::logger::log(error ? verbosity::VERBOSITY_ERROR : verbosity::VERBOSITY_INFO,
        "excel",
        0,
        text.c_str());
#else
    send(error ? ERROR_LINE : INFO_LINE, text);
#endif
}
}  // namespace xsigma_xll

#else  // other systems only build the add-in to test it

namespace xsigma_xll
{
void open_log(const char*) {}
void show_log() {}
void write_log(bool, const std::string&) {}
}  // namespace xsigma_xll

#endif
