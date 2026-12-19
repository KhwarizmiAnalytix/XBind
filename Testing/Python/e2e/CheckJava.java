// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

import io.xsigma.bind.Tuple2;
import java.lang.ref.WeakReference;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;
import xsb_demo.Circle;
import xsb_demo.Color;
import xsb_demo.Demo;
import xsb_demo.ExchangeCalendar;
import xsb_demo.HolidaySource;
import xsb_demo.Point;
import xsb_demo.Shape;
import xsb_demo.ShapeRegistry;
import xsb_demo.VectorD;
import xsb_second.Collections;
import xsb_second.Factory;
import xsb_second.Holder;
import xsb_second.LeaseProbe;
import xsb_second.UnitSquare;

/** Runs against the built demo jars. With an argument, leaves a Java object registered in C++. */
public final class CheckJava {
    static void check(boolean ok, String what) {
        if (!ok) {
            throw new AssertionError(what);
        }
    }

    static void same(Object actual, Object expected) {
        check(expected == null ? actual == null : expected.equals(actual),
                "expected " + expected + ", got " + actual);
    }

    static <T extends Throwable> T fails(Class<T> type, String message, Runnable body) {
        try {
            body.run();
        } catch (Throwable t) {
            check(type.isInstance(t) && String.valueOf(t.getMessage()).contains(message),
                    "expected " + type + " " + message + ", got " + t);
            return type.cast(t);
        }
        throw new AssertionError("expected " + type);
    }

    static boolean collected(BooleanSupplier done) throws InterruptedException {
        for (int i = 0; i < 100 && !done.getAsBoolean(); ++i) {
            System.gc();
            Thread.sleep(20);
        }
        return done.getAsBoolean();
    }

    static class Square extends Shape {
        private final double side;

        Square(double side) {
            super(Color.GREEN);
            this.side = side;
        }

        @Override
        public double area() {
            return side * side;
        }

        @Override
        public String name() {
            return "square, not " + super.name();
        }
    }

    static void values() {
        same(Demo.nextWeekday(LocalDate.of(2026, 11, 27)), LocalDate.of(2026, 11, 30));
        same(Demo.nextWeekday(LocalDate.of(2026, 11, 27), 2), LocalDate.of(2026, 12, 2));
        same(Demo.nextWeekday(LocalDate.of(2026, 11, 27), null), LocalDate.of(2026, 11, 30));
        same(Demo.nextWeekday(null), null);
        same(Demo.doubleTenor("3M"), "6M");
        fails(IllegalArgumentException.class, "bad tenor unit", () -> Demo.doubleTenor("3Q"));
        fails(IllegalArgumentException.class, "NULL", () -> Demo.doubleTenor(null));
        fails(IllegalArgumentException.class, "NUL", () -> Demo.doubleTenor("3M\0"));
        fails(IndexOutOfBoundsException.class, "", () -> ShapeRegistry.fromString("missing"));
        same(Color.fromValue(2), Color.BLUE);
    }

    static void objects() {
        Circle c = new Circle(2.0);
        same(c.color(), Color.BLUE);
        same(c.scaledArea(), 2 * c.area());
        check(new Circle(1.0).equals(new Circle(1.0)), "equals");
        check(!new Circle(1.0).equals(new Circle(2.0)), "not equals");
        same(new Circle(1.0).hashCode(), new Circle(1.0).hashCode());
        // from_string is also a constructor
        check(new Circle("2.0").equals(c), "made from text");
        same(new Circle("2.0", Color.RED).color(), Color.RED);
        Point p = new Point(3, 4);
        same(p.norm(), 5.0);
        same(p.norm(1.0), 7.0);
        same(p.add(new Point(1, 1)).x(), 4.0);
        same(p.negate().y(), -4.0);
        p.setX(10);
        same(p.x(), 10.0);
        check(p.toString().startsWith("(10"), p.toString());
        same(p.toArray()[1], 4.0); // bindings/extensions/java/PointExtension.java
        same(new VectorD(3, 2.5).sum(), 7.5);
        fails(IllegalArgumentException.class, "out of range", () -> new VectorD(-1));
        same(Demo.applyTwice(x -> x * 3, 1.0), 9.0);
        ExchangeCalendar cal = new ExchangeCalendar();
        check(Demo.checkHoliday(cal, LocalDate.of(2026, 12, 25)), "as its first base");
        check(cal.asWeekendRule().isWeekend(LocalDate.of(2026, 12, 12)), "as its second base");
        same(cal.label(), "exchange");
        c.close();
        c.close();
        fails(IllegalStateException.class, "closed", c::radius);
    }

    static void javaClasses() throws InterruptedException {
        Square sq = new Square(3.0);
        same(sq.scaledArea(2.0), 18.0); // C++ calls the Java override
        same(sq.name(), "square, not shape");
        same(sq.sides(), 0);
        ShapeRegistry.registerShape("SQ", new Square(2.0)); // only C++ keeps it alive
        check(!collected(() -> ShapeRegistry.totalArea() != 4.0), "collected while C++ uses it");
        check(ShapeRegistry.fromString("SQ") instanceof Square, "identity");
        for (int i = 0; i < 16; ++i) {
            ShapeRegistry.registerShape("T" + i, new Square(1.0));
        }
        same(ShapeRegistry.totalAreaParallel(4), 20.0); // C++ threads calling Java
        for (int i = 0; i < 16; ++i) {
            ShapeRegistry.unregisterShape("T" + i);
        }
        WeakReference<Shape> weak = new WeakReference<>(ShapeRegistry.fromString("SQ"));
        ShapeRegistry.unregisterShape("SQ");
        check(collected(() -> weak.get() == null), "collected after C++ lets go");

        HolidaySource first = new HolidaySource() {
            @Override
            public boolean isHoliday(LocalDate d) {
                return d.getDayOfMonth() == 1;
            }
        };
        check(Demo.checkHoliday(first, LocalDate.of(2026, 1, 1)), "anonymous class");

        IllegalStateException thrown = new IllegalStateException("from Java");
        Shape broken = new Shape() {
            @Override
            public double area() {
                throw thrown;
            }
        };
        check(fails(IllegalStateException.class, "from Java", broken::scaledArea) == thrown,
                "the same exception comes back");
    }

    static void collections() {
        Map<String, double[]> scaled =
                Collections.scale(Map.of("é", new double[] {1, 2}, "", new double[0]), 2.0);
        same(scaled.get("é")[1], 4.0);
        same(scaled.get("").length, 0);
        LocalDate day = LocalDate.of(2026, 1, 15);
        same(Collections.reversed(List.of(new Tuple2<>(day, 1.0), new Tuple2<>(day.plusDays(1), 2.0))),
                List.of(new Tuple2<>(day.plusDays(1), 2.0), new Tuple2<>(day, 1.0)));
        same(Collections.triple(7).first(), 7);
        same(Collections.triple(null).first(), -1);
        same(Collections.triple(null).third(), Color.GREEN);
        List<Shape> shapes = List.of(new Circle(1.0), new Square(3.0), new UnitSquare());
        List<Shape> seen = new ArrayList<>();
        same(Collections.best(shapes, s -> {
            seen.add(s);
            return s.area();
        }), 9.0);
        check(seen.get(1) == shapes.get(1) && seen.get(0) instanceof Circle, "callback arguments");
        same(seen.get(0).area(), shapes.get(0).area()); // shared, so still valid
    }

    static void leases() {
        LeaseProbe p = new LeaseProbe();
        same(p.run(x -> {
            Thread closer = new Thread(p::close);
            closer.start();
            try {
                closer.join(5000);
            } catch (InterruptedException e) {
                throw new AssertionError(e);
            }
            check(!closer.isAlive(), "close blocked on an in-flight call");
            same(LeaseProbe.live(), 1);
            fails(IllegalStateException.class, "closed", () -> p.run(y -> y));
            return x;
        }), 4.0);
        same(LeaseProbe.live(), 0);
        LeaseProbe other = new LeaseProbe();
        fails(IllegalStateException.class, "closed", () -> LeaseProbe.count(List.of(other, p)));
        same(LeaseProbe.count(List.of(other, other)), 2);
        fails(IllegalStateException.class, "callback failure", () -> other.run(x -> {
            other.close();
            same(LeaseProbe.live(), 1);
            throw new IllegalStateException("callback failure");
        }));
        same(LeaseProbe.live(), 0);
    }

    static void twoLibraries() {
        Holder h = new Holder();
        same(h.kept(), null);
        h.keep(new Circle(2.0));
        check(h.kept() instanceof Circle, "most derived class of the other library");
        Square sq = new Square(3.0);
        h.keep(sq);
        check(h.kept() == sq, "identity across libraries");
        same(h.area(), 9.0);
        check(new UnitSquare() instanceof Shape, "derived from the other library's class");
        same(new UnitSquare().scaledArea(5.0), 5.0);

        AtomicReference<Shape> lent = new AtomicReference<>();
        Factory factory = new Factory() {
            @Override
            public Shape make(double[] sizes, LocalDate on) {
                same(on, LocalDate.of(2026, 12, 25));
                return sizes.length == 0 ? null : new Circle(sizes[0]);
            }

            @Override
            public String describe(Shape s) {
                lent.set(s);
                return super.describe(s) + "!";
            }
        };
        same(factory.run(new double[] {1.0}), "C++ circle!");
        same(factory.run(new double[0]), "nothing");
        fails(IllegalStateException.class, "closed", () -> lent.get().area());
    }

    public static void main(String[] args) throws Exception {
        if (args.length > 0) {
            ShapeRegistry.registerShape("LEFT", new Square(1.0));
            return;
        }
        values();
        objects();
        javaClasses();
        collections();
        leases();
        twoLibraries();
        System.out.println("ok");
    }
}
