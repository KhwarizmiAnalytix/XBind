#pragma once
#include "demo/demo_export.h"
namespace inv {
class DEMO_EXPOSE DEMO_EXTENSIBLE rule { public: virtual bool check(int x) const = 0; };
}
