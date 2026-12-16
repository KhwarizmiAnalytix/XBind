// C++ extension hook merged into the generated Circle binding (plan section 4.5).
#include <pybind11/pybind11.h>

#include "demo/shape.h"

namespace py = pybind11;

void xsigma_extend_circle(py::module_& /*m*/, py::handle cls)
{
    py::class_<demo::circle, demo::shape, py::smart_holder> c =
        py::reinterpret_borrow<py::class_<demo::circle, demo::shape, py::smart_holder>>(cls);
    c.def("diameter", [](const demo::circle& self) { return 2.0 * self.radius(); });
}
