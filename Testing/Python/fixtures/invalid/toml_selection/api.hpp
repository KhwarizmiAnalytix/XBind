#if defined(__XSIGMA_WRAP__)
#define SAMPLE_HIDE __attribute__((annotate("xsigma:hide")))
#else
#define SAMPLE_HIDE
#endif
namespace sample {
SAMPLE_HIDE double scale(double x);
int scale(int x);
}
