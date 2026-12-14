// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
//
// Stands in for Excel: loads an add-in, lets it register, and checks that every function it
// registers is exported under that name, with Excel's calling convention. What the functions
// compute is checked by check_excel.py.
#include <cstdio>
#include <string>

#define WIN32_LEAN_AND_MEAN
#include <windows.h>

namespace
{
// XLOPER12, as far as this host needs it.
struct cell
{
    union
    {
        double             number;
        const wchar_t*     text;  // the first character is the length
        unsigned long long size[3];
    };
    unsigned type;
};
static_assert(sizeof(cell) == 32, "cell must have the layout of XLOPER12");

constexpr unsigned NUMBER = 0x1;
constexpr unsigned TEXT   = 0x2;
constexpr int      FREE = 0x4000, ADDIN_NAME = 0x4009, REGISTER = 149;

HMODULE library    = nullptr;
int     registered = 0;
int     missing    = 0;
wchar_t addin[]    = L"\x0008"
                  L"demo.xll";

std::string ascii(const cell& c)
{
    std::string out;
    for (int i = 1; i <= c.text[0]; ++i)
    {
        out += static_cast<char>(c.text[i]);
    }
    return out;
}

int __stdcall excel(int function, int count, cell** arguments, cell* result)
{
    if (function == FREE)
    {
        return 0;
    }
    if (function == ADDIN_NAME)
    {
        result->type = TEXT;
        result->text = addin;
        return 0;
    }
    if (function == REGISTER && count > 1)
    {
        const std::string symbol = ascii(*arguments[1]);
        ++registered;
        if (::GetProcAddress(library, symbol.c_str()) == nullptr)
        {
            ++missing;
            std::printf("registered but not exported: %s\n", symbol.c_str());
        }
        result->type   = NUMBER;
        result->number = 1;
        return 0;
    }
    return 32;  // xlretFailed
}

template <typename F> F symbol(const char* name)
{
    auto* found = reinterpret_cast<void*>(::GetProcAddress(library, name));
    if (found == nullptr)
    {
        std::printf("not exported: %s\n", name);
        ::ExitProcess(1);
    }
    return reinterpret_cast<F>(found);
}
}  // namespace

int wmain(int argc, wchar_t** argv)
{
    library = argc == 2 ? ::LoadLibraryW(argv[1]) : nullptr;
    if (library == nullptr)
    {
        std::printf("cannot load the add-in, error %lu\n", ::GetLastError());
        return 1;
    }
    using callback             = int(__stdcall*)(int, int, cell**, cell*);
    const auto set_entry_point = symbol<void(__stdcall*)(callback)>("SetExcel12EntryPt");
    const auto open            = symbol<int(__stdcall*)()>("xlAutoOpen");
    const auto release         = symbol<void(__stdcall*)(cell*)>("xlAutoFree12");
    const auto info            = symbol<cell*(__stdcall*)(const cell*)>("xlAddInManagerInfo12");
    const auto handles         = symbol<cell*(__stdcall*)()>("xsigma_xll_handles");

    set_entry_point(&excel);
    const bool opened = open() == 1;

    cell action{};
    action.type      = NUMBER;
    action.number    = 1;
    cell*      title = info(&action);
    const bool named = (title->type & 0xFFF) == TEXT;
    release(title);
    release(handles());

    std::printf("%u-bit: xlAutoOpen %s, %d functions registered, %d not exported, title %s\n",
        static_cast<unsigned>(8 * sizeof(void*)),
        opened ? "ok" : "failed",
        registered,
        missing,
        named ? "ok" : "missing");
    return opened && named && registered > 0 && missing == 0 ? 0 : 1;
}
