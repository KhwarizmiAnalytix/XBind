# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Behaviour of the module generated from Testing/Python/fixtures/cases: C++ that used to crash or to
give wrong results (docs/design-review-2026-12-12.md). Run with the module on PYTHONPATH."""

from __future__ import annotations

import gc
import sys
import weakref
from collections.abc import Callable
from typing import Any

import numpy as np
import xsb_cases as c


def check_text_factories() -> None:
    class Filtered(c.RateSource, c.RateFilter):
        def __init__(self) -> None:
            c.RateSource.__init__(self)
            c.RateFilter.__init__(self)

        def rate(self) -> int:
            return 7

        def accepts(self, rate: int) -> bool:
            return rate > 0

    source = Filtered()
    assert source.accepts(source.rate())
    c.RateSource.save(source)
    try:
        assert c.RateSource("saved") is source
        assert c.RateSource(key="saved") is source
        assert c.RateSource.lookup(text="saved") is source
        assert c.RateSource(text="saved") is source
        assert c.RateSource(text="saved", index=0) is source
        raises(ValueError, "missing", lambda: c.RateFilter(name="missing"))
    finally:
        c.RateSource.clear()


def check_factory_and_field_keywords() -> None:
    import pickle

    writable = c.QuoteText(value=3)
    writable.value = 4
    assert writable.value == 4
    for quote in (
        c.QuoteText(text="6", scale=2),
        c.QuoteText("6", scale=2),
        c.QuoteText.parse("12"),
        pickle.loads(pickle.dumps(c.QuoteText(text="12"))),
    ):
        assert quote.value == 12
        raises(TypeError, "read-only", lambda q=quote: setattr(q, "value", 0))


def check_selection() -> None:
    assert c.Interpolator().evaluate(4.0) == c.interpolate(4.0) == 9.0
    assert c.annotated_interpolate(4.0) == c.interpolate(4.0)


def check_matrix_buffers() -> None:
    for matrix_type, dtype in ((c.MatrixD, np.float64), (c.Matrix8, np.float32)):
        matrix = matrix_type(2, 3, 1.5)
        ref = weakref.ref(matrix)
        view = np.asarray(matrix)
        assert view.shape == (2, 3) and view.dtype == dtype
        assert view.flags.c_contiguous and view.flags.writeable
        assert np.shares_memory(view, np.asarray(matrix))
        view[1, 2] = 8
        assert matrix.at(1, 2) == 8
        matrix.set(0, 1, 4)
        assert view[0, 1] == 4
        matrix.fill(9)
        del matrix
        gc.collect()
        assert ref() is not None and (view == 9).all()
        del view
        gc.collect()
        assert ref() is None
        for shape in ((0, 3), (2, 0)):
            assert memoryview(matrix_type(*shape)).shape == shape

    columns = np.asarray(c.ColumnsView())
    assert columns.flags.f_contiguous and not columns.flags.writeable
    assert columns.tolist() == [[1, 3, 5], [2, 4, 6]]
    frozen = memoryview(c.frozen_matrix())
    assert frozen.readonly and frozen[0, 1] == 7
    raises(TypeError, "read-only", lambda: frozen.__setitem__((0, 1), 0.0))
    raises(TypeError, "", lambda: memoryview(c.BitMatrix()))


def raises(error: type[BaseException], text: str, call: Callable[[], Any]) -> None:
    try:
        call()
    except error as e:
        assert text in str(e), f"{text!r} not in {e}"
        assert type(e) is error, type(e)
    else:
        raise AssertionError(f"expected {error.__name__}: {text}")


def check_date_inputs() -> None:
    assert c.event_day(12.75) == 12.75
    assert c.event_day("01Jan1900") == 1
    raises(ValueError, "expected January 1900", lambda: c.event_day(32.0))
    raises(ValueError, "invalid event date", lambda: c.event_day("bad"))


def check_variants() -> None:
    import datetime

    assert c.days(datetime.date(1900, 1, 12)) == 12
    assert c.days("5Y") == 500
    assert c.days("01Jan1900") == 1  # text that only the date can read
    assert c.days(12.75) == 12.75
    raises(ValueError, "invalid event date; invalid period bad", lambda: c.days("bad"))
    raises(TypeError, "incompatible function arguments", lambda: c.days([]))
    ladder = c.Ladder(first=1.0, later=[2.0, 3.0])
    assert (c.last(7), c.last(7.5), c.last(ladder)) == (7, 7.5, 3)
    assert c.rate_of(0.25) == 0.25 and c.rate_of(c.Curve(0.5)) == 0.5
    raises(TypeError, "incompatible function arguments", lambda: c.rate_of(None))
    assert c.read_all(["1.5", "a"]) == [1.5, "a"]
    assert c.twice(2) == 4 and c.twice([1, 2.5]) == [2, 5]


def check_null() -> None:  # M1
    raises(TypeError, "incompatible function arguments", lambda: c.price(None))
    raises(
        TypeError, "incompatible function arguments", lambda: c.total([c.Curve(), None])
    )
    assert c.price(c.Curve(0.5)) == 50
    assert c.total([c.Curve(1), c.Curve(2)]) == 3
    assert c.price_or_zero(None) == 0 and c.is_default() and c.is_default(None)
    assert not c.is_default(c.Curve())


def check_const() -> None:  # W7
    official = c.official()
    raises(TypeError, "read-only", lambda: official.set_rate(8.88))
    raises(TypeError, "read-only", lambda: setattr(official, "spread", 1.0))
    raises(TypeError, "read-only", lambda: c.bump(official))
    raises(TypeError, "read-only", lambda: c.bump_shared(official))
    raises(TypeError, "read-only", lambda: c.officials()[0].set_rate(1.0))
    assert official.rate() == 0.05 and c.price(official) == 5
    assert c.official() is official
    official = None  # the mark does not depend on this Python object
    raises(TypeError, "read-only", lambda: c.official().set_rate(1.0))

    mine = c.Curve()
    mine.set_rate(0.1)
    c.bump(mine)
    c.bump_shared(mine)
    assert abs(mine.rate() - 2.1) < 1e-12

    desk = c.Desk()
    raises(TypeError, "read-only", lambda: desk.view().set_rate(1.0))
    view = desk.view()
    desk.edit().set_rate(
        0.7
    )  # the same object, now reached through a non-const function
    assert view.rate() == 0.7
    desk.own.set_rate(0.3)
    assert desk.own.rate() == 0.3
    fixed = c.official_desk()
    raises(TypeError, "read-only", fixed.edit)
    raises(TypeError, "read-only", lambda: fixed.own.set_rate(1.0))


def check_lending() -> None:  # M2
    kept = []

    class Pricer(c.Pricer):
        def price(self, i: c.Inst) -> float:
            assert type(i) is c.Swap and i.kind() == 2
            kept.append(i)
            return float(len(i.ccy))

    size = float(len(c.Swap().ccy))
    assert Pricer().run() == size
    raises(ReferenceError, "duration of a call", lambda: kept[0].ccy)
    raises(TypeError, "incompatible", lambda: c.Pricer.price(Pricer(), kept[0]))
    assert c.with_swap(lambda i: len(i.ccy) + i.kind()) == size + 2
    kept.clear()
    gc.collect()


class Square(c.Fn):
    def f(self, x: float) -> float:
        return x * x


class NeedsArguments(c.Fn):
    def __init__(self, n: int) -> None:
        super().__init__()
        self.n = n

    def f(self, x: float) -> float:
        return x * self.n


def check_threads() -> None:  # M3
    job = c.Job(Square())
    assert job.value == 16.0


def check_static_storage() -> None:  # M4: the process must end normally afterwards
    c.Settings.set_default(Square())
    c.Settings.on_change(lambda i: None)
    assert c.Settings.apply(3.0) == 9.0


def check_kept() -> None:  # S2
    curve = c.Curve(0.25)
    holder = c.Holder(curve)
    references = sys.getrefcount(curve)
    del curve
    gc.collect()
    assert holder.rate() == 0.25 and references > 2
    holder.use(c.Curve(0.5))
    gc.collect()
    assert holder.rate() == 0.5


def check_using() -> None:  # W1 to W3
    assert c.Both().source() == "second"
    scale = c.TextScale()
    assert (
        scale.times(2.0) == 6
        and scale.times(2.0, 3.0) == 12
        and scale.times("ab") == "abab"
    )
    facade = c.Facade()
    facade.raise_(2) if hasattr(facade, "raise_") else getattr(facade, "raise")(2)
    facade.tag = "new"
    assert facade.level() == 3 and c.Facade.limit() == 10 and facade.tag == "new"
    leaf = c.Leaf()
    assert leaf.deep() == 7 and leaf.deep(2) == 14 and leaf.shallow() == 3


def check_special_members() -> None:  # B1, B5
    assert c.Renamed("a").name() == "a" and c.Renamed("a", 1).name() == "a1"
    raises(TypeError, "incompatible", c.Renamed)
    odd = c.OddFields(3)
    odd.low_bits, odd.shared, odd.text = 5, 11, "t"
    assert (odd.low_bits, odd.shared, odd.fixed, odd.lvalue_only()) == (5, 11, 5, "t")
    assert c.OddFields(1).shared == 11
    raises(AttributeError, "", lambda: setattr(odd, "fixed", 1))
    car = c.Car()
    car.motor.power = 7
    assert car.motor.power == 7
    raises(AttributeError, "", lambda: setattr(car, "motor", c.Engine()))

    class Step(c.NamedStep):
        def do_run(self, x: float) -> float:
            return x + 1

    assert Step().run(1.0) == 2.0 and Step().label() == "step"

    class Leaf(c.Leaf):
        def twice(self, x: int) -> int:
            return 3 * x

    assert Leaf().twice(2) == 6


def check_properties() -> None:  # B6
    class Quote(c.Quote):
        def __init__(self) -> None:
            super().__init__()
            self.offset = 1.0

        @property
        def mid(self) -> float:
            return super().mid + self.offset

        @mid.setter
        def mid(self, value: float) -> None:
            self.offset = value

    quote = Quote()
    assert quote.mid == 2.5 and quote.doubled() == 5.0
    quote.assign(4.0)
    assert quote.offset == 4.0 and quote.doubled() == 11.0
    plain = c.Quote()
    plain.mid = 3.0
    assert plain.doubled() == 6.0

    class ReadOnly(c.Quote):
        @property
        def mid(self) -> float:
            return 10.0

    fixed = ReadOnly()
    fixed.assign(1.0)  # no setter in the script, so the one of C++
    assert fixed.doubled() == 20.0


def check_types() -> None:  # B4, W4, W6, S4
    assert c.sum([1, 2.5]) == 3.5 and c.sum(()) == 0 and c.constants() == [1.0, 2.5]
    assert c.rates_price(1.0) == 2.0
    assert [c.uses(), c.uses(), c.uses(5), c.uses(step=2)] == [1, 1, 5, 2]
    mine = c.Options()
    assert c.uses(1, mine) == 1 and c.uses(o=mine, step=1) == 2
    assert hash(c.Curve()) == hash(c.Curve(2.0))


def check_templates() -> None:  # B1, B2, W9
    m = c.MatrixD(2, 3, 1.5)
    assert (m.rows(), m.size(), m.at(1, 2), c.MatrixD.block()) == (2, 6, 1.5, 4)
    m.set(0, 1, 4.0)
    total = m + c.MatrixD(2, 3)
    assert total.at(0, 1) == 4.0 and total.at(0, 0) == 1.5
    m.fill(2.0)  # from the base template
    assert m.at(1, 1) == 2.0 and m.layout() == c.MatrixD.Order.ROWS
    assert c.Matrix8(1, 1).at(0, 0) == 0.0 and c.Matrix8.block() == 8
    assert c.BitMatrix().describe() == "bits"
    samples = c.Samples(3)
    samples.fill(1.0)
    assert samples.size() == 3


def check_exceptions() -> None:  # S1
    raises(c.LibraryError, "library", lambda: c.fail("library"))
    raises(c.BadQuote, "quote", lambda: c.fail("quote"))
    assert issubclass(c.BadQuote, c.LibraryError) and issubclass(
        c.LibraryError, RuntimeError
    )
    for kind, error in (
        ("overflow", OverflowError),
        ("range", ValueError),
        ("index", IndexError),
        ("logic", RuntimeError),
        ("argument", ValueError),
    ):
        raises(error, kind, lambda kind=kind: c.fail(kind))  # type: ignore[misc]


def check_package_state() -> None:
    import copy
    import pickle

    # A list property writes itself back (a field, and a getter with a setter).
    bag = c.Bag()
    bag.items.append(1)
    bag.items.extend([2, 3])
    bag.items[0] = 10
    assert bag.items == [10, 2, 3]
    items = bag.items
    items.remove(2)
    assert bag.items == [10, 3] and items == [10, 3]
    bag.items += [4]
    assert bag.items == [10, 3, 4]
    items = bag.items
    assert items.pop() == 4 and bag.items == [10, 3]
    bag.items.clear()
    assert bag.items == []
    tracks = c.Playlist()
    tracks.tracks.append("a")
    tracks.tracks.extend(["b", "c"])
    assert tracks.tracks == ["a", "b", "c"]
    raises(ValueError, "at most 3", lambda: tracks.tracks.append("d"))
    assert tracks.tracks == ["a", "b", "c"]  # the change was refused, so it is not kept
    assert type(pickle.loads(pickle.dumps(tracks.tracks))) is list

    # A list property without a setter refuses changes: they would be kept nowhere.
    catalog = c.Catalog()
    assert catalog.ids == [1, 2, 3]
    for change in (
        lambda: catalog.ids.append(4),
        lambda: catalog.ids.extend([4]),
        lambda: catalog.ids.__setitem__(0, 9),
        lambda: catalog.ids.clear(),
        lambda: catalog.ids.sort(),
    ):
        raises(TypeError, "Catalog.ids is read-only", change)  # type: ignore[arg-type]
    raises(AttributeError, "", lambda: setattr(catalog, "ids", [1]))
    assert catalog.ids == [1, 2, 3] and sorted(catalog.ids) == [1, 2, 3]
    assert type(pickle.loads(pickle.dumps(catalog.ids))) is list

    # A plain struct takes its writable fields as keywords, converted as by assignment.
    made = c.Bag(items=[1, 2], scale=2)
    assert made.items == [1, 2] and made.scale == 2.0 and isinstance(made.scale, float)
    assert c.Bag().scale == 1.0 and c.Bag(scale=0.0).scale == 0.0
    raises(
        TypeError,
        "has no field 'size'; its fields are items, scale",
        lambda: c.Bag(size=1),
    )
    raises(TypeError, "", lambda: c.Bag(scale="wide"))

    # By fields, by constructor arguments, by text.
    bag.items = [7, 8]
    bag.scale = 2.5
    again = pickle.loads(pickle.dumps(bag))
    assert again is not bag and again.items == [7, 8] and again.scale == 2.5
    box = c.Box(3, 4)
    for copied in (pickle.loads(pickle.dumps(box)), copy.deepcopy(box)):
        assert copied is not box and (copied.width, copied.height) == (3, 4)
    label = c.Label.from_string("hello")
    assert pickle.loads(pickle.dumps(label)).to_string() == "hello"
    assert pickle.loads(pickle.dumps(label)).to_string() == label.to_string()
    for protocol in range(2, pickle.HIGHEST_PROTOCOL + 1):
        assert pickle.loads(pickle.dumps(box, protocol)).width == 3

    # A script's own subclass is rebuilt from its class and attributes; an object that C++
    # made has nothing to rebuild it from.
    square = Square()
    square.scale = 3
    copied = pickle.loads(pickle.dumps(square))
    assert type(copied) is Square and copied is not square and copied.scale == 3
    assert copy.deepcopy(square).scale == 3
    raises(
        pickle.PicklingError,
        "without arguments",
        lambda: pickle.dumps(NeedsArguments(1)),
    )

    # Objects that are not recognised stay unpicklable, with pickle's own error.
    try:
        pickle.dumps(c.Curve())
    except TypeError:
        pass
    else:
        raise AssertionError("a class without a way to rebuild it was pickled")


if __name__ == "__main__":
    for name, check in list(globals().items()):
        if name.startswith("check_"):
            check()
    print("ok")
