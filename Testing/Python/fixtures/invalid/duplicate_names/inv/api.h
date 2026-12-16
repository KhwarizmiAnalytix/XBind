#pragma once
#include "demo/demo_export.h"
namespace rates {
class DEMO_EXPOSE curve { public: double rate() const; };
DEMO_EXPOSE double price(double x);
DEMO_EXPOSE double price(double x, double y); // fine: an overload
}
namespace credit {
class DEMO_EXPOSE curve { public: double spread() const; };
DEMO_EXPOSE double price(double x);
DEMO_EXPOSE DEMO_NAME("credit_yield") double yield(double x); // fine: renamed
}
namespace rates { DEMO_EXPOSE double yield(double x); }
