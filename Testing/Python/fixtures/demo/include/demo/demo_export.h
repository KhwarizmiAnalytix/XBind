// Annotation macros for the demo fixture library (the block each library adds to its
// export header; see docs/annotations.md).
#pragma once

#if defined(__XSIGMA_WRAP__)  // defined only while XBind parses the headers
#define DEMO_EXPOSE      __attribute__((annotate("xsigma:expose")))
#define DEMO_HIDE        __attribute__((annotate("xsigma:hide")))
#define DEMO_NAME(n)     __attribute__((annotate("xsigma:name=" n)))
#define DEMO_EXCEL_HANDLE(n) __attribute__((annotate("xsigma:excel_handle=" n)))
#define DEMO_EXCEL(n)    __attribute__((annotate("xsigma:excel=" n)))
#define DEMO_ONLY(langs) __attribute__((annotate("xsigma:only=" langs)))
#define DEMO_PROPERTY    __attribute__((annotate("xsigma:property")))
#define DEMO_THREADSAFE  __attribute__((annotate("xsigma:threadsafe")))
#define DEMO_VALUE(kind) __attribute__((annotate("xsigma:value=" #kind)))
#define DEMO_EXTENSIBLE  __attribute__((annotate("xsigma:extensible")))
#define DEMO_NULLABLE    __attribute__((annotate("xsigma:nullable")))
#define DEMO_KEPT        __attribute__((annotate("xsigma:kept")))
#else
#define DEMO_EXPOSE
#define DEMO_HIDE
#define DEMO_NAME(n)
#define DEMO_EXCEL_HANDLE(n)
#define DEMO_EXCEL(n)
#define DEMO_ONLY(langs)
#define DEMO_PROPERTY
#define DEMO_THREADSAFE
#define DEMO_VALUE(kind)
#define DEMO_EXTENSIBLE
#define DEMO_NULLABLE
#define DEMO_KEPT
#endif

#include <memory>

namespace demo
{
template <typename T>
using ptr_const = std::shared_ptr<const T>;
}  // namespace demo
