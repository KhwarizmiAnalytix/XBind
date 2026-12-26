// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

import io.xbind.NativeException;
import java.time.LocalDate;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;
import xsb_cases.BadQuote;
import xsb_cases.Both;
import xsb_cases.Car;
import xsb_cases.Cases;
import xsb_cases.Curve;
import xsb_cases.Desk;
import xsb_cases.Facade;
import xsb_cases.Fn;
import xsb_cases.Holder;
import xsb_cases.Inst;
import xsb_cases.Job;
import xsb_cases.Ladder;
import xsb_cases.Leaf;
import xsb_cases.LibraryError;
import xsb_cases.MatrixD;
import xsb_cases.MatrixDOrder;
import xsb_cases.NamedStep;
import xsb_cases.OddFields;
import xsb_cases.Options;
import xsb_cases.Pricer;
import xsb_cases.Quote;
import xsb_cases.Renamed;
import xsb_cases.Samples;
import xsb_cases.Settings;
import xsb_cases.Swap;
import xsb_cases.TextScale;

/** The cases of check_cases.py, from Java. */
public final class CheckCases {
    static void check(boolean ok, String what) {
        if (!ok) {
            throw new AssertionError(what);
        }
    }

    static void same(Object actual, Object expected) {
        check(expected == null ? actual == null : expected.equals(actual),
                "expected " + expected + ", got " + actual);
    }

    static void fails(Class<? extends Throwable> type, String message, Runnable body) {
        try {
            body.run();
        } catch (Throwable t) {
            check(t.getClass() == type && String.valueOf(t.getMessage()).contains(message),
                    "expected " + type + " " + message + ", got " + t);
            return;
        }
        throw new AssertionError("expected " + type);
    }

    static void variants() {
        same(Cases.days(LocalDate.of(1900, 1, 12)), 12.0);
        same(Cases.days("5Y"), 500.0);
        fails(IllegalArgumentException.class, "invalid period bad", () -> Cases.days("bad"));
        fails(IllegalArgumentException.class, "expected LocalDate or String, got Double",
                () -> Cases.days(1.0));
        fails(IllegalArgumentException.class, "got null", () -> Cases.days(null));
        Ladder ladder = new Ladder();
        ladder.setLater(new double[] {2, 3});
        same(Cases.last(7), 7.0);
        same(Cases.last(7L), 7.0);
        same(Cases.last(7.5F), 7.5);
        same(Cases.last(ladder), 3.0);
        same(Cases.rateOf(new Curve(0.5)), 0.5);
        same(Cases.readAll(List.of("1.5", "a")), List.of(1.5, "a"));
        same(Cases.twice(2), 4.0);
        same(((double[]) Cases.twice(new double[] {1, 2.5}))[1], 5.0);
    }

    static void nulls() { // M1
        fails(IllegalArgumentException.class, "object argument is NULL", () -> Cases.price(null));
        same(Cases.priceOrZero(null), 0.0);
        fails(IllegalArgumentException.class, "in a container argument is NULL",
                () -> Cases.total(Arrays.asList(new Curve(), null)));
    }

    static void readOnly() { // W7
        Curve official = Cases.official();
        same(official.rate(), 0.05);
        fails(IllegalArgumentException.class, "read-only", () -> official.setRate(8.0));
        fails(IllegalArgumentException.class, "read-only", () -> official.setSpread(8.0));
        fails(IllegalArgumentException.class, "read-only", () -> Cases.bump(official));
        fails(IllegalArgumentException.class, "read-only",
                () -> Cases.officials().get(0).setRate(8.0));
        Desk desk = new Desk();
        fails(IllegalArgumentException.class, "read-only", () -> desk.view().setRate(1.0));
        desk.edit().setRate(1.0);
        same(desk.view().rate(), 1.0);
        same(Cases.official().rate(), 0.05);
    }

    static void lent() { // M2
        AtomicReference<Inst> seen = new AtomicReference<>();
        same(new Pricer() {
            @Override
            public double price(Inst i) {
                seen.set(i);
                check(((Swap) i).ccy().startsWith("a currency"), "the whole object");
                return i.kind();
            }
        }.run(), 2.0);
        fails(IllegalStateException.class, "closed", () -> seen.get().kind());
        same(Cases.withSwap(i -> {
            seen.set(i);
            return (double) i.kind();
        }), 2.0);
        fails(IllegalStateException.class, "closed", () -> seen.get().kind());
    }

    static void lifetime() { // M3, M4, S2
        Fn triple = new Fn() {
            @Override
            public double f(double x) {
                return 3 * x;
            }
        };
        same(new Job(triple).value(), 18.0);
        Settings.setDefault(triple);
        Settings.onChange(i -> { });
        same(Settings.apply(2.0), 6.0);
        Curve curve = new Curve(0.25);
        Holder holder = new Holder(curve);
        curve.close();
        same(holder.rate(), 0.25);
    }

    static void members() { // W1 to W3, W6, B1, B4, B5, B6
        same(new Both().source(), "second");
        TextScale scale = new TextScale();
        same(scale.times("ab"), "abab");
        same(scale.times(2.0), 6.0);
        same(scale.times(2.0, 3.0), 12.0);
        Facade facade = new Facade();
        facade.raise(2);
        same(facade.level(), 3);
        same(Facade.limit(), 10);
        same(facade.tag(), "impl");
        same(new Renamed("a", 2).name(), "a2");
        OddFields odd = new OddFields(3);
        odd.setLowBits(5);
        odd.setShared(11);
        same(odd.lowBits() + odd.shared() + odd.fixed(), 21);
        Car car = new Car();
        car.motor().setPower(7);
        same(car.motor().power(), 7);
        same(Cases.uses() + Cases.uses(), 2);
        Options shared = new Options();
        Cases.uses(1, shared);
        same(Cases.uses(1, shared), 2);
        same(Cases.sum(new double[] {1, 2.5}), 3.5);
        same(Cases.constants()[1], 2.5);
        same(new Leaf() {
            @Override
            public int twice(int x) {
                return deep(x);
            }
        }.twice(2), 14);
        same(new NamedStep() {
            @Override
            protected double doRun(double x) {
                return x + 1;
            }
        }.run(1.0), 2.0);
        same(new Quote() {
            @Override
            public double mid() {
                return super.mid() + 1;
            }
        }.doubled(), 5.0);
        same(Cases.ratesPrice(1.0), 2.0);
    }

    static void templates() { // B1, B2, W9
        same(new xsb_cases.Interpolator().evaluate(4.0), 9.0);
        same(Cases.interpolate(4.0), 9.0);
        same(Cases.annotatedInterpolate(4.0), 9.0);
        MatrixD m = new MatrixD(2, 3, 1.5);
        same(m.size(), 6L);
        m.set(1, 2, 4.0);
        same(m.add(m).at(1, 2), 8.0);
        same(m.layout(), MatrixDOrder.ROWS);
        same(MatrixD.block(), 4);
        same(new Samples(3).size(), 3L);
        fails(IndexOutOfBoundsException.class, "", () -> m.at(9, 9));
    }

    static void results() { // S1, S3, S4
        fails(IllegalArgumentException.class, "argument", () -> Cases.fail("argument"));
        fails(IllegalArgumentException.class, "range", () -> Cases.fail("range"));
        fails(IndexOutOfBoundsException.class, "index", () -> Cases.fail("index"));
        fails(ArithmeticException.class, "overflow", () -> Cases.fail("overflow"));
        fails(NativeException.class, "logic", () -> Cases.fail("logic"));
        fails(LibraryError.class, "library", () -> Cases.fail("library"));
        fails(BadQuote.class, "quote", () -> Cases.fail("quote"));
        check(NativeException.class.isAssignableFrom(LibraryError.class)
                && LibraryError.class.isAssignableFrom(BadQuote.class), "bases of the exceptions");
        same(new Curve().hash(), -256L);
    }

    public static void main(String[] args) {
        variants();
        nulls();
        readOnly();
        lent();
        lifetime();
        members();
        templates();
        results();
        System.out.println("ok");
    }
}
