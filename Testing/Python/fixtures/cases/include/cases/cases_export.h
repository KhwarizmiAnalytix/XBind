// Annotation macros for the "cases" fixture library (the block each library adds to its
// export header; see docs/annotations.md).
#pragma once

#if defined(__XSIGMA_WRAP__)  // defined only while XsigmaBind parses the headers
#define CASES_EXPOSE      __attribute__((annotate("xsigma:expose")))
#define CASES_HIDE        __attribute__((annotate("xsigma:hide")))
#define CASES_NAME(n)     __attribute__((annotate("xsigma:name=" n)))
#define CASES_EXCEL(n)    __attribute__((annotate("xsigma:excel=" n)))
#define CASES_ONLY(langs) __attribute__((annotate("xsigma:only=" langs)))
#define CASES_PROPERTY    __attribute__((annotate("xsigma:property")))
#define CASES_THREADSAFE  __attribute__((annotate("xsigma:threadsafe")))
#define CASES_VALUE(kind) __attribute__((annotate("xsigma:value=" #kind)))
#define CASES_BUFFER(layout) __attribute__((annotate("xsigma:buffer=" #layout)))
#define CASES_EXTENSIBLE  __attribute__((annotate("xsigma:extensible")))
#define CASES_NULLABLE    __attribute__((annotate("xsigma:nullable")))
#define CASES_KEPT        __attribute__((annotate("xsigma:kept")))
#else
#define CASES_EXPOSE
#define CASES_HIDE
#define CASES_NAME(n)
#define CASES_EXCEL(n)
#define CASES_ONLY(langs)
#define CASES_PROPERTY
#define CASES_THREADSAFE
#define CASES_VALUE(kind)
#define CASES_BUFFER(layout)
#define CASES_EXTENSIBLE
#define CASES_NULLABLE
#define CASES_KEPT
#endif

