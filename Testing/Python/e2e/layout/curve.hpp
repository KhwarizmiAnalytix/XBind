// Layout regression: the same two doubles in different orders.
#pragma once
namespace pricing {
struct curve {
#ifdef ALTERNATIVE_LAYOUT
    double discount_;
    double rate_;
#else
    double rate_;
    double discount_;
#endif
};
static_assert(sizeof(curve) == 2 * sizeof(double));
static_assert(alignof(curve) == alignof(double));
}
// Only the field offsets can distinguish the two compiled layouts now.
#undef ALTERNATIVE_LAYOUT
