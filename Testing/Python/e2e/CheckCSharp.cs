// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

// Runs against the built demo assemblies. With an argument, leaves a C# object registered in C++.
using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using XsbDemo;
using XsbSecond;

public static class CheckCSharp
{
    static void Check(bool ok, string what)
    {
        if (!ok)
        {
            throw new InvalidOperationException(what);
        }
    }

    static void Same(object? actual, object? expected) =>
        Check(Equals(expected, actual), $"expected {expected ?? "null"}, got {actual ?? "null"}");

    static T Fails<T>(string message, Action body)
        where T : Exception
    {
        try
        {
            body();
        }
        catch (Exception t)
        {
            Check(t.GetType() == typeof(T) && t.Message.Contains(message), $"expected {typeof(T)} {message}, got {t}");
            return (T)t;
        }
        throw new InvalidOperationException($"expected {typeof(T)}");
    }

    static bool Collected(Func<bool> done)
    {
        for (int i = 0; i < 100 && !done(); ++i)
        {
            GC.Collect();
            GC.WaitForPendingFinalizers();
            Thread.Sleep(20);
        }
        return done();
    }

    sealed class Square : Shape
    {
        private readonly double side;

        public Square(double side)
            : base(XsbDemo.Color.Green)
        {
            this.side = side;
        }

        public override double Area() => side * side;

        public override string Name() => "square, not " + base.Name();
    }

    sealed class FirstOfMonth : HolidaySource
    {
        public override bool IsHoliday(DateOnly? d) => d?.Day == 1;
    }

    sealed class Broken : Shape
    {
        private readonly Exception thrown;

        public Broken(Exception thrown)
        {
            this.thrown = thrown;
        }

        public override double Area() => throw thrown;
    }

    static void Values()
    {
        Same(Demo.NextWeekday(new DateOnly(2026, 11, 27)), new DateOnly(2026, 11, 30));
        Same(Demo.NextWeekday(new DateOnly(2026, 11, 27), 2), new DateOnly(2026, 12, 2));
        Same(Demo.NextWeekday(new DateOnly(2026, 11, 27), null), new DateOnly(2026, 11, 30));
        Same(Demo.NextWeekday(null), null);
        Same(Demo.DoubleTenor("3M"), "6M");
        Fails<ArgumentException>("bad tenor unit", () => Demo.DoubleTenor("3Q"));
        Fails<ArgumentException>("NULL", () => Demo.DoubleTenor(null!));
        Fails<ArgumentException>("NUL", () => Demo.DoubleTenor("3M\0"));
        Fails<IndexOutOfRangeException>("", () => ShapeRegistry.FromString("missing"));
        Same((Color)2, Color.Blue);
    }

    static void Objects()
    {
        Circle c = new(2.0);
        Same(c.Color(), Color.Blue);
        Same(c.ScaledArea(), 2 * c.Area());
        Check(new Circle(1.0).Equals(new Circle(1.0)), "equals");
        Check(!new Circle(1.0).Equals(new Circle(2.0)), "not equals");
        Same(new Circle(1.0).GetHashCode(), new Circle(1.0).GetHashCode());
        // from_string is also a constructor
        Check(new Circle("2.0").Equals(c), "made from text");
        Same(new Circle("2.0", Color.Red).Color(), Color.Red);
        Point p = new(3, 4);
        Same(p.Norm(), 5.0);
        Same(p.Norm(1.0), 7.0);
        Same(p.Add(new Point(1, 1)).X(), 4.0);
        Same(p.Negate().Y(), -4.0);
        p.SetX(10);
        Same(p.X(), 10.0);
        Check(p.ToString().StartsWith("(10"), p.ToString());
        Same(p.ToArray()[1], 4.0); // bindings/extensions/csharp/Point.cs
        Same(new VectorD(3, 2.5).Sum(), 7.5);
        Fails<ArgumentException>("out of range", () => new VectorD(-1));
        Same(Demo.ApplyTwice(x => x * 3, 1.0), 9.0);
        ExchangeCalendar cal = new();
        Check(Demo.CheckHoliday(cal, new DateOnly(2026, 12, 25)), "as its first base");
        Check(cal.AsWeekendRule().IsWeekend(new DateOnly(2026, 12, 12)), "as its second base");
        Same(cal.Label(), "exchange");
        c.Dispose();
        c.Dispose();
        Fails<ObjectDisposedException>("closed", () => c.Radius());
    }

    static void CSharpClasses()
    {
        Square sq = new(3.0);
        Same(sq.ScaledArea(2.0), 18.0); // C++ calls the C# override
        Same(sq.Name(), "square, not shape");
        Same(sq.Sides(), 0);
        WeakReference<Shape> weak = RegisterSquare();
        for (int i = 0; i < 16; ++i)
        {
            ShapeRegistry.RegisterShape("T" + i, new Square(1.0));
        }
        Same(ShapeRegistry.TotalAreaParallel(4), 20.0); // C++ threads calling C#
        for (int i = 0; i < 16; ++i)
        {
            ShapeRegistry.UnregisterShape("T" + i);
        }
        ShapeRegistry.UnregisterShape("SQ");
        Check(Collected(() => !weak.TryGetTarget(out _)), "collected after C++ lets go");

        Check(Demo.CheckHoliday(new FirstOfMonth(), new DateOnly(2026, 1, 1)), "own class");

        InvalidOperationException thrown = new("from C#");
        Broken broken = new(thrown);
        Check(ReferenceEquals(Fails<InvalidOperationException>("from C#", () => broken.ScaledArea()), thrown),
            "the same exception comes back");
    }

    // A method of its own, so that no local of the caller keeps the object alive.
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    static WeakReference<Shape> RegisterSquare()
    {
        ShapeRegistry.RegisterShape("SQ", new Square(2.0)); // only C++ keeps it alive
        Check(!Collected(() => ShapeRegistry.TotalArea() != 4.0), "collected while C++ uses it");
        Check(ShapeRegistry.FromString("SQ") is Square, "identity");
        return new WeakReference<Shape>(ShapeRegistry.FromString("SQ")!);
    }

    static void CollectionsAndTuples()
    {
        Dictionary<string, double[]> scaled = Collections.Scale(
            new() { ["é"] = new double[] { 1, 2 }, [""] = Array.Empty<double>() }, 2.0);
        Same(scaled["é"][1], 4.0);
        Same(scaled[""].Length, 0);
        DateOnly day = new(2026, 1, 15);
        List<(DateOnly?, double)> reversed = Collections.Reversed(new() { (day, 1.0), (day.AddDays(1), 2.0) });
        Same(reversed.Count, 2);
        Same(reversed[0], ((DateOnly?)day.AddDays(1), 2.0));
        Same(reversed[1], ((DateOnly?)day, 1.0));
        Same(Collections.Triple(7).Item1, 7);
        Same(Collections.Triple(null).Item1, -1);
        Same(Collections.Triple(null).Item3, Color.Green);
        List<Shape?> shapes = new() { new Circle(1.0), new Square(3.0), new UnitSquare() };
        List<Shape?> seen = new();
        Same(Collections.Best(shapes, s =>
        {
            seen.Add(s);
            return s!.Area();
        }), 9.0);
        Check(ReferenceEquals(seen[1], shapes[1]) && seen[0] is Circle, "callback arguments");
        Same(seen[0]!.Area(), shapes[0]!.Area()); // shared, so still valid
    }

    sealed class MyFactory : Factory
    {
        public Shape? Lent;

        public override Shape? Make(double[] sizes, DateOnly? on)
        {
            Same(on, new DateOnly(2026, 12, 25));
            return sizes.Length == 0 ? null : new Circle(sizes[0]);
        }

        public override string Describe(Shape s)
        {
            Lent = s;
            return base.Describe(s) + "!";
        }
    }

    static void Leases()
    {
        LeaseProbe p = new();
        Same(p.Run(x =>
        {
            Thread closer = new(p.Dispose);
            closer.Start();
            Check(closer.Join(5000), "Dispose blocked on an in-flight call");
            Same(LeaseProbe.Live(), 1);
            Fails<ObjectDisposedException>("closed", () => p.Run(y => y));
            return x;
        }), 4.0);
        Same(LeaseProbe.Live(), 0);
        LeaseProbe other = new();
        Fails<ObjectDisposedException>("closed", () => LeaseProbe.Count(new() { other, p }));
        Same(LeaseProbe.Count(new() { other, other }), 2);
        Fails<InvalidOperationException>("callback failure", () => other.Run(x =>
        {
            other.Dispose();
            Same(LeaseProbe.Live(), 1);
            throw new InvalidOperationException("callback failure");
        }));
        Same(LeaseProbe.Live(), 0);
    }

    static void TwoLibraries()
    {
        Holder h = new();
        Same(h.Kept(), null);
        h.Keep(new Circle(2.0));
        Check(h.Kept() is Circle, "most derived class of the other library");
        Square sq = new(3.0);
        h.Keep(sq);
        Check(ReferenceEquals(h.Kept(), sq), "identity across libraries");
        Same(h.Area(), 9.0);
        Check(new UnitSquare() is Shape, "derived from the other library's class");
        Same(new UnitSquare().ScaledArea(5.0), 5.0);

        MyFactory factory = new();
        Same(factory.Run(new[] { 1.0 }), "C++ circle!");
        Same(factory.Run(Array.Empty<double>()), "nothing");
        Fails<ObjectDisposedException>("closed", () => factory.Lent!.Area());
    }

    public static int Main(string[] args)
    {
        if (args.Length > 0)
        {
            ShapeRegistry.RegisterShape("LEFT", new Square(1.0));
            return 0;
        }
        Values();
        Objects();
        CSharpClasses();
        CollectionsAndTuples();
        Leases();
        TwoLibraries();
        Console.WriteLine("ok");
        return 0;
    }
}
