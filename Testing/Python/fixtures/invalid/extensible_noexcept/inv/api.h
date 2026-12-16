#pragma once
#include "demo/demo_export.h"
namespace inv {
class DEMO_EXPOSE base { public:
    virtual ~base() = default;
    virtual bool ready() const noexcept { return true; }
    virtual int size() const noexcept { return 0; }
    int count() const noexcept { return 1; }
};
class DEMO_EXPOSE DEMO_EXTENSIBLE rule : public base { public:
    int size() const noexcept final { return 1; }
    virtual int total() const { return 2; }
    virtual bool check(int x) const noexcept = 0;
};
}
