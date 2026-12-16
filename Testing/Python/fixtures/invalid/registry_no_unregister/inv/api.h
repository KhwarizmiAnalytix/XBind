#pragma once
#include <functional>
#include <memory>
#include <string>
#include "demo/demo_export.h"
namespace inv {
class DEMO_EXPOSE source { public: virtual ~source() = default; };
class DEMO_EXPOSE DEMO_EXTENSIBLE script_source : public source { public: virtual int get() const = 0; };
class DEMO_EXPOSE plain { public: int size() const; };
class DEMO_EXPOSE registry {
public:
    // Errors: a script can implement what these keep.
    static void register_source(const std::string& name, std::shared_ptr<const source> value);
    static void register_callback(const std::string& name, const std::function<int(int)>& value);
    // Fine: released at exit, or never a script object.
    static void register_script(const std::string& name, std::shared_ptr<const script_source> value);
    static void unregister_script(const std::string& name);
    static void register_plain(const std::string& name, std::shared_ptr<const plain> value);
};
}
