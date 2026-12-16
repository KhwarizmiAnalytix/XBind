"""Pure-Python extension merged into the generated Point class (plan section 4.5)."""

from __future__ import annotations

from typing import Any


def extend(cls: Any) -> None:
    def as_tuple(self: Any) -> tuple[float, float]:
        return (self.x, self.y)

    cls.as_tuple = as_tuple
