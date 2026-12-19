// These settings must reach the parser and the generated wrapper too.
#if FACTOR != 2 || OFFSET != 1
#error Missing private compile settings from Arithmetic
#endif

namespace sample {
double interpolate(double x);
}
