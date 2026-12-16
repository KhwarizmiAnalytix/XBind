#pragma once
#include "demo/demo_export.h"
namespace inv {
class DEMO_EXPOSE left { public: int size() const; };
class DEMO_EXPOSE right { public: int size() const; };
class DEMO_EXPOSE both : public left, public right { public: both() = default; };
class DEMO_EXPOSE resolved : public left, public right { public: using left::size; };
}
