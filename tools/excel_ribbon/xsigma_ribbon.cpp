// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
//
// The XSigma tab of Excel's ribbon: a COM add-in with one button, which shows the log window
// of the generated .xll add-ins again. An .xll cannot add to the ribbon by itself.
// It knows the add-ins only through their window (see xsigma_log_window.cpp), and is
// registered for the current user by regsvr32.

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <oaidl.h>
#include <oleauto.h>

#include <atomic>
#include <new>
#include <string>

namespace
{
constexpr wchar_t CLASS_ID[]    = L"{7C0B8B0E-5E0A-4C55-9C1E-2B7C9E0D4A61}";
constexpr wchar_t PROGRAM_ID[]  = L"XSigma.Ribbon";
constexpr wchar_t DESCRIPTION[] = L"XSigma ribbon tab";

constexpr CLSID CLSID_RIBBON = {
    0x7C0B8B0E, 0x5E0A, 0x4C55, {0x9C, 0x1E, 0x2B, 0x7C, 0x9E, 0x0D, 0x4A, 0x61}};
// Office's two interfaces, written out so that building needs no Office type library.
constexpr IID IID_EXTENSIBILITY = {
    0xB65AD801, 0xABAF, 0x11D0, {0xBB, 0x8B, 0x00, 0xA0, 0xC9, 0x0F, 0x27, 0x44}};
constexpr IID IID_RIBBON_EXTENSIBILITY = {
    0x000C0396, 0x0000, 0x0000, {0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46}};

// These two are the protocol of the log window.
constexpr wchar_t LOG_WINDOW_CLASS[] = L"XSigmaLogWindow1";
constexpr UINT    SHOW_MESSAGE       = WM_APP + 1;

constexpr DISPID  ON_SHOW_LOG = 1;
constexpr wchar_t RIBBON[] =
    LR"(<customUI xmlns="http://schemas.microsoft.com/office/2006/01/customui">
  <ribbon>
    <tabs>
      <tab id="xsigmaTab" label="XSigma">
        <group id="xsigmaLogGroup" label="Diagnostics">
          <button id="xsigmaShowLog" label="Log window" size="large"
                  imageMso="ReviewShowAllComments" onAction="OnShowLog"
                  screentip="Log window"
                  supertip="Shows what the XSigma add-ins have logged."/>
        </group>
      </tab>
    </tabs>
  </ribbon>
</customUI>)";

std::atomic<long> objects{0};

void show_log()
{
    HWND at = nullptr;
    while ((at = ::FindWindowExW(nullptr, at, LOG_WINDOW_CLASS, nullptr)) != nullptr)
    {
        DWORD process = 0;
        ::GetWindowThreadProcessId(at, &process);
        if (process == ::GetCurrentProcessId())
        {
            ::PostMessageW(at, SHOW_MESSAGE, 0, 0);
            return;
        }
    }
    ::MessageBoxW(::GetActiveWindow(),
        L"No XSigma add-in is loaded, so there is no log to show.",
        L"XSigma",
        MB_OK | MB_ICONINFORMATION);
}

struct extensibility : IDispatch
{
    virtual HRESULT STDMETHODCALLTYPE OnConnection(IDispatch*, int, IDispatch*, SAFEARRAY**) = 0;
    virtual HRESULT STDMETHODCALLTYPE OnDisconnection(int, SAFEARRAY**)                      = 0;
    virtual HRESULT STDMETHODCALLTYPE OnAddInsUpdate(SAFEARRAY**)                            = 0;
    virtual HRESULT STDMETHODCALLTYPE OnStartupComplete(SAFEARRAY**)                         = 0;
    virtual HRESULT STDMETHODCALLTYPE OnBeginShutdown(SAFEARRAY**)                           = 0;
};

struct ribbon_extensibility : IDispatch
{
    virtual HRESULT STDMETHODCALLTYPE GetCustomUI(BSTR id, BSTR* xml) = 0;
};

class ribbon final : public extensibility, public ribbon_extensibility
{
public:
    ribbon() { ++objects; }

    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id, void** out) override
    {
        if (id == IID_IUnknown || id == IID_IDispatch || id == IID_EXTENSIBILITY)
        {
            *out = static_cast<extensibility*>(this);
        }
        else if (id == IID_RIBBON_EXTENSIBILITY)
        {
            *out = static_cast<ribbon_extensibility*>(this);
        }
        else
        {
            *out = nullptr;
            return E_NOINTERFACE;
        }
        AddRef();
        return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return ++references_; }
    ULONG STDMETHODCALLTYPE Release() override
    {
        const ULONG left = --references_;
        if (left == 0)
        {
            delete this;
        }
        return left;
    }

    HRESULT STDMETHODCALLTYPE GetTypeInfoCount(UINT* count) override
    {
        *count = 0;
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetTypeInfo(UINT, LCID, ITypeInfo**) override { return E_NOTIMPL; }
    // Office finds the button's onAction by its name.
    HRESULT STDMETHODCALLTYPE GetIDsOfNames(
        REFIID, LPOLESTR* names, UINT count, LCID, DISPID* ids) override
    {
        if (count != 1 || ::lstrcmpiW(names[0], L"OnShowLog") != 0)
        {
            return DISP_E_UNKNOWNNAME;
        }
        ids[0] = ON_SHOW_LOG;
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE Invoke(
        DISPID id, REFIID, LCID, WORD, DISPPARAMS*, VARIANT*, EXCEPINFO*, UINT*) override
    {
        if (id != ON_SHOW_LOG)
        {
            return DISP_E_MEMBERNOTFOUND;
        }
        show_log();
        return S_OK;
    }

    HRESULT STDMETHODCALLTYPE OnConnection(IDispatch*, int, IDispatch*, SAFEARRAY**) override
    {
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE OnDisconnection(int, SAFEARRAY**) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE OnAddInsUpdate(SAFEARRAY**) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE OnStartupComplete(SAFEARRAY**) override { return S_OK; }
    HRESULT STDMETHODCALLTYPE OnBeginShutdown(SAFEARRAY**) override { return S_OK; }

    HRESULT STDMETHODCALLTYPE GetCustomUI(BSTR, BSTR* xml) override
    {
        *xml = ::SysAllocString(RIBBON);
        return *xml != nullptr ? S_OK : E_OUTOFMEMORY;
    }

private:
    ~ribbon() { --objects; }
    std::atomic<ULONG> references_{1};
};

class factory final : public IClassFactory
{
public:
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id, void** out) override
    {
        if (id != IID_IUnknown && id != IID_IClassFactory)
        {
            *out = nullptr;
            return E_NOINTERFACE;
        }
        *out = static_cast<IClassFactory*>(this);
        return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return 2; }  // it is never destroyed
    ULONG STDMETHODCALLTYPE Release() override { return 1; }
    HRESULT STDMETHODCALLTYPE CreateInstance(IUnknown* outer, REFIID id, void** out) override
    {
        *out = nullptr;
        if (outer != nullptr)
        {
            return CLASS_E_NOAGGREGATION;
        }
        auto* made = new (std::nothrow) ribbon;
        if (made == nullptr)
        {
            return E_OUTOFMEMORY;
        }
        const HRESULT result = made->QueryInterface(id, out);
        made->Release();
        return result;
    }
    HRESULT STDMETHODCALLTYPE LockServer(BOOL lock) override
    {
        lock ? ++objects : --objects;
        return S_OK;
    }
};

//---------------------------------------------------------------------- registration
bool set_value(const std::wstring& key, const wchar_t* name, DWORD type, const void* data, DWORD size)
{
    return ::RegSetKeyValueW(HKEY_CURRENT_USER, key.c_str(), name, type, data, size) ==
           ERROR_SUCCESS;
}

bool set_text(const std::wstring& key, const wchar_t* name, const std::wstring& text)
{
    return set_value(key,
        name,
        REG_SZ,
        text.c_str(),
        static_cast<DWORD>((text.size() + 1) * sizeof(wchar_t)));
}

// Windows keeps the 32-bit and the 64-bit classes apart; Excel's list of add-ins is one.
const std::wstring CLASS_KEY   = std::wstring(L"Software\\Classes\\CLSID\\") + CLASS_ID;
const std::wstring PROGRAM_KEY = std::wstring(L"Software\\Classes\\") + PROGRAM_ID;
const std::wstring ADDIN_KEY =
    std::wstring(L"Software\\Microsoft\\Office\\Excel\\Addins\\") + PROGRAM_ID;

HINSTANCE this_module = nullptr;
}  // namespace

BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH)
    {
        this_module = module;
        ::DisableThreadLibraryCalls(module);
    }
    return TRUE;
}

STDAPI DllGetClassObject(REFCLSID id, REFIID interface_id, LPVOID* out)
{
    static factory the_factory;
    if (id != CLSID_RIBBON)
    {
        *out = nullptr;
        return CLASS_E_CLASSNOTAVAILABLE;
    }
    return the_factory.QueryInterface(interface_id, out);
}

STDAPI DllCanUnloadNow()
{
    return objects == 0 ? S_OK : S_FALSE;
}

STDAPI DllRegisterServer()
{
    wchar_t     path[MAX_PATH];
    const DWORD length = ::GetModuleFileNameW(this_module, path, MAX_PATH);
    if (length == 0 || length == MAX_PATH)
    {
        return E_FAIL;
    }
    constexpr DWORD at_start = 3;  // LoadBehavior: connected, and loaded when Excel starts
    const bool      done =
        set_text(CLASS_KEY, nullptr, DESCRIPTION) &&
        set_text(CLASS_KEY + L"\\InprocServer32", nullptr, path) &&
        set_text(CLASS_KEY + L"\\InprocServer32", L"ThreadingModel", L"Apartment") &&
        set_text(CLASS_KEY + L"\\ProgID", nullptr, PROGRAM_ID) &&
        set_text(PROGRAM_KEY + L"\\CLSID", nullptr, CLASS_ID) &&
        set_text(ADDIN_KEY, L"FriendlyName", DESCRIPTION) &&
        set_text(ADDIN_KEY, L"Description", L"The XSigma tab: shows the add-ins' log window.") &&
        set_value(ADDIN_KEY, L"LoadBehavior", REG_DWORD, &at_start, sizeof at_start);
    return done ? S_OK : E_FAIL;
}

STDAPI DllUnregisterServer()
{
    for (const std::wstring& key : {CLASS_KEY, PROGRAM_KEY, ADDIN_KEY})
    {
        const LSTATUS status = ::RegDeleteTreeW(HKEY_CURRENT_USER, key.c_str());
        if (status != ERROR_SUCCESS && status != ERROR_FILE_NOT_FOUND)
        {
            return E_FAIL;
        }
    }
    return S_OK;
}
