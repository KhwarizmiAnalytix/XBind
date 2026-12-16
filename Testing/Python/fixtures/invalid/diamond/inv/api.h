#pragma once
#include "demo/demo_export.h"
namespace inv {
class DEMO_EXPOSE root { public: virtual ~root() = default; };
class DEMO_EXPOSE a : public root {};
class DEMO_EXPOSE b : public root {};
class DEMO_EXPOSE bad_diamond : public a, public b {};
class DEMO_EXPOSE va : public virtual root {};
class DEMO_EXPOSE vb : public virtual root {};
class DEMO_EXPOSE good_diamond : public va, public vb {};
}
