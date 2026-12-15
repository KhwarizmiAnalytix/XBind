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
#include <richedit.h>

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cwchar>
#include <cwctype>
#include <iterator>
#include <thread>
#include <utility>
#include <vector>

#pragma comment(lib, "user32")
#pragma comment(lib, "gdi32")
#pragma comment(lib, "comdlg32")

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
constexpr int         TOOLBAR_HEIGHT = 32;
constexpr int         HEADER_HEIGHT  = 20;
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
    ID_CLOSE
};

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
} ui;

int px(int size)
{
    return static_cast<int>(size * ui.scale + 0.5);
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
    if (!ui.f.colors)
    {
        return RGB(0, 0, 0);
    }
    return kind == ERROR_LINE ? RGB(200, 0, 0) : kind == WARNING_LINE ? RGB(170, 100, 0) : RGB(0, 0, 0);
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
        mark.dwMask      = CFM_BACKCOLOR;
        mark.crBackColor = HIT_COLOR;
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
    return ::SendMessageW(::GetDlgItem(ui.window, id), BM_GETCHECK, 0, 0) == BST_CHECKED;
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
    const int bar    = px(TOOLBAR_HEIGHT);
    const int head   = px(HEADER_HEIGHT);
    const int top    = bar + head;
    const int height = std::max(0, static_cast<int>(client.bottom) - top);
    const int split  = px(SPLIT_WIDTH);
    const int least  = px(MIN_PANE_WIDTH);

    int live_width = width;
    if (ui.file_open)
    {
        live_width = std::clamp(
            static_cast<int>(width * ui.ratio), least, std::max(least, width - least - split));
    }
    ui.live_width = live_width;
    ::MoveWindow(ui.live.header, 0, bar, live_width, head, TRUE);
    ::MoveWindow(ui.live.edit, 0, top, live_width, height, TRUE);

    const int file_at = live_width + split;
    const int show    = ui.file_open ? SW_SHOWNA : SW_HIDE;
    ::ShowWindow(ui.file.header, show);
    ::ShowWindow(ui.file.edit, show);
    if (ui.file_open)
    {
        ::MoveWindow(ui.file.header, file_at, bar, width - file_at, head, TRUE);
        ::MoveWindow(ui.file.edit, file_at, top, width - file_at, height, TRUE);
    }
    ::EnableWindow(ui.reload, ui.file_open);
    ::EnableWindow(ui.close, ui.file_open);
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
    case WM_SIZE:
        layout();
        return 0;
    case WM_GETMINMAXINFO:
        reinterpret_cast<MINMAXINFO*>(l)->ptMinTrackSize = {px(700), px(220)};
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
            apply(false);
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
                at.y >= px(TOOLBAR_HEIGHT))
            {
                ::SetCursor(::LoadCursorW(nullptr, MAKEINTRESOURCEW(32644)));  // left and right
                return TRUE;
            }
        }
        break;
    case WM_LBUTTONDOWN:
        if (ui.file_open && static_cast<short>(LOWORD(l)) >= ui.live_width &&
            static_cast<short>(LOWORD(l)) < ui.live_width + px(SPLIT_WIDTH))
        {
            ui.dragging = true;
            ::SetCapture(window);
        }
        return 0;
    case WM_MOUSEMOVE:
        if (ui.dragging)
        {
            RECT client{};
            ::GetClientRect(window, &client);
            if (client.right > 0)
            {
                ui.ratio = std::clamp(
                    static_cast<double>(static_cast<short>(LOWORD(l))) / client.right, 0.1, 0.9);
                layout();
            }
        }
        return 0;
    case WM_LBUTTONUP:
        if (ui.dragging)
        {
            ui.dragging = false;
            ::ReleaseCapture();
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

HWND make(HINSTANCE module,
    const wchar_t*  type,
    const wchar_t*  text,
    DWORD           style,
    int             x,
    int             width,
    int             id,
    DWORD           extended = 0)
{
    const HWND control = ::CreateWindowExW(extended,
        type,
        text,
        WS_CHILD | WS_VISIBLE | style,
        px(x),
        px(5),
        px(width),
        px(22),
        ui.window,
        reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)),
        module,
        nullptr);
    ::SendMessageW(control, WM_SETFONT, reinterpret_cast<WPARAM>(::GetStockObject(DEFAULT_GUI_FONT)), FALSE);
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
    p.edit = ::CreateWindowExW(WS_EX_CLIENTEDGE,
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
    return p.edit;
}

void run_window(HINSTANCE module, HANDLE ready)
{
    ::LoadLibraryW(L"Msftedit.dll");  // the rich edit control
    WNDCLASSW type{};
    type.lpfnWndProc   = window_proc;
    type.hInstance     = module;
    type.hCursor       = ::LoadCursorW(nullptr, MAKEINTRESOURCEW(32512));  // the arrow
    type.hbrBackground = reinterpret_cast<HBRUSH>(static_cast<INT_PTR>(COLOR_BTNFACE + 1));
    type.lpszClassName = WINDOW_CLASS;
    ::RegisterClassW(&type);

    if (const HDC screen_dc = ::GetDC(nullptr))
    {
        ui.scale = ::GetDeviceCaps(screen_dc, LOGPIXELSX) / 96.0;
        ::ReleaseDC(nullptr, screen_dc);
    }
    RECT screen{};
    ::SystemParametersInfoW(SPI_GETWORKAREA, 0, &screen, 0);
    const int width  = std::min(px(1000), static_cast<int>(screen.right - screen.left));
    const int height = px(360);
    ui.window        = ::CreateWindowExW(0,
        WINDOW_CLASS,
        L"XSigma log",
        WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN,
        screen.right - width,
        screen.bottom - height,
        width,
        height,
        nullptr,
        nullptr,
        module,
        nullptr);

    // The toolbar: what to show, what to look for, and a file to read beside the live log.
    const HFONT gui = static_cast<HFONT>(::GetStockObject(DEFAULT_GUI_FONT));
    const DWORD box = BS_AUTOCHECKBOX | WS_TABSTOP;
    const DWORD tab = BS_PUSHBUTTON | WS_TABSTOP;
    make(module, L"BUTTON", L"Info", box, 6, 52, ID_INFO);
    make(module, L"BUTTON", L"Warn", box, 60, 58, ID_WARN);
    make(module, L"BUTTON", L"Error", box, 120, 58, ID_ERROR);
    make(module, L"BUTTON", L"Colors", box, 182, 62, ID_COLORS);
    for (const int id : {ID_INFO, ID_WARN, ID_ERROR, ID_COLORS})
    {
        ::SendMessageW(::GetDlgItem(ui.window, id), BM_SETCHECK, BST_CHECKED, 0);
    }
    make(module, L"STATIC", L"Search:", SS_RIGHT | SS_CENTERIMAGE, 254, 46, 0);
    ui.search = make(module, L"EDIT", L"", ES_AUTOHSCROLL | WS_TABSTOP, 304, 170, ID_SEARCH, WS_EX_CLIENTEDGE);
    make(module, L"BUTTON", L"Prev", tab, 478, 40, ID_PREV);
    make(module, L"BUTTON", L"Next", tab, 520, 40, ID_NEXT);
    make(module, L"BUTTON", L"Only matches", box, 566, 100, ID_ONLY);
    make(module, L"BUTTON", L"Open file...", tab, 686, 84, ID_OPEN);
    ui.reload = make(module, L"BUTTON", L"Reload", tab, 774, 54, ID_RELOAD);
    ui.close  = make(module, L"BUTTON", L"Close file", tab, 832, 76, ID_CLOSE);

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
    ui.ready      = true;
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
