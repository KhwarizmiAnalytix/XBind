// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

// The cases of check_cases.py, from C#.
using System;
using System.Collections.Generic;
using XBind;
using XsbCases;

public static class CheckCases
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

    static void Fails<T>(string message, Action body)
        where T : Exception
    {
        try
        {
            body();
        }
        catch (Exception t)
        {
            Check(t.GetType() == typeof(T) && t.Message.Contains(message), $"expected {typeof(T)} {message}, got {t}");
            return;
        }
        throw new InvalidOperationException($"expected {typeof(T)}");
    }

    sealed class MyPricer : Pricer
    {
        public Inst? Seen;

        public override double Price(Inst i)
        {
            Seen = i;
            Check(((Swap)i).Ccy().StartsWith("a currency"), "the whole object");
            return i.Kind();
        }
    }

    sealed class Triple : Fn
    {
        public override double F(double x) => 3 * x;
    }

    sealed class MyLeaf : Leaf
    {
        public override int Twice(int x) => Deep(x);
    }

    sealed class MyStep : NamedStep
    {
        protected override double DoRun(double x) => x + 1;
    }

    sealed class MyQuote : Quote
    {
        public override double Mid() => base.Mid() + 1;
    }

    static void Variants()
    {
        Same(Cases.Days(new DateOnly(1900, 1, 12)), 12.0);
        Same(Cases.Days("5Y"), 500.0);
        Fails<ArgumentException>("invalid period bad", () => Cases.Days("bad"));
        Fails<ArgumentException>("expected DateOnly or String, got Double", () => Cases.Days(1.0));
        Fails<ArgumentException>("got null", () => Cases.Days(null!));
        Ladder ladder = new();
        ladder.SetLater(new double[] { 2, 3 });
        Same(Cases.Last(7), 7.0);
        Same(Cases.Last(7L), 7.0);
        Same(Cases.Last(7.5F), 7.5);
        Same(Cases.Last(ladder), 3.0);
        Same(Cases.RateOf(new Curve(0.5)), 0.5);
        List<object> read = Cases.ReadAll(new() { "1.5", "a" });
        Same(read[0], 1.5);
        Same(read[1], "a");
        Same(Cases.Twice(2), 4.0);
        Same(((double[])Cases.Twice(new[] { 1, 2.5 }))[1], 5.0);
    }

    static void Nulls() // M1
    {
        Fails<ArgumentException>("object argument is NULL", () => Cases.Price(null));
        Same(Cases.PriceOrZero(null), 0.0);
        Fails<ArgumentException>("in a container argument is NULL", () => Cases.Total(new() { new Curve(), null }));
    }

    static void ReadOnly() // W7
    {
        Curve official = Cases.Official()!;
        Same(official.Rate(), 0.05);
        Fails<ArgumentException>("read-only", () => official.SetRate(8.0));
        Fails<ArgumentException>("read-only", () => official.SetSpread(8.0));
        Fails<ArgumentException>("read-only", () => Cases.Bump(official));
        Fails<ArgumentException>("read-only", () => Cases.Officials()[0]!.SetRate(8.0));
        Desk desk = new();
        Fails<ArgumentException>("read-only", () => desk.View().SetRate(1.0));
        desk.Edit().SetRate(1.0);
        Same(desk.View().Rate(), 1.0);
        Same(Cases.Official()!.Rate(), 0.05);
    }

    static void Lent() // M2
    {
        MyPricer pricer = new();
        Same(pricer.Run(), 2.0);
        Fails<ObjectDisposedException>("closed", () => pricer.Seen!.Kind());
        Inst? seen = null;
        Same(Cases.WithSwap(i =>
        {
            seen = i;
            return i.Kind();
        }), 2.0);
        Fails<ObjectDisposedException>("closed", () => seen!.Kind());
    }

    static void Lifetime() // M3, M4, S2
    {
        Triple triple = new();
        Same(new Job(triple).Value(), 18.0);
        Settings.SetDefault(triple);
        Settings.OnChange(i => { });
        Same(Settings.Apply(2.0), 6.0);
        Curve curve = new(0.25);
        Holder holder = new(curve);
        curve.Dispose();
        Same(holder.Rate(), 0.25);
    }

    static void Members() // W1 to W3, W6, B1, B4, B5, B6
    {
        Same(new Both().Source(), "second");
        TextScale scale = new();
        Same(scale.Times("ab"), "abab");
        Same(scale.Times(2.0), 6.0);
        Same(scale.Times(2.0, 3.0), 12.0);
        Facade facade = new();
        facade.Raise(2);
        Same(facade.Level(), 3);
        Same(Facade.Limit(), 10);
        Same(facade.Tag(), "impl");
        Same(new Renamed("a", 2).Name(), "a2");
        OddFields odd = new(3);
        odd.SetLowBits(5);
        odd.SetShared(11);
        Same(odd.LowBits() + odd.Shared() + odd.Fixed(), 21);
        Car car = new();
        car.Motor().SetPower(7);
        Same(car.Motor().Power(), 7);
        Same(Cases.Uses() + Cases.Uses(), 2);
        Options shared = new();
        Cases.Uses(1, shared);
        Same(Cases.Uses(1, shared), 2);
        Same(Cases.Sum(new[] { 1, 2.5 }), 3.5);
        Same(Cases.Constants()[1], 2.5);
        Same(new MyLeaf().Twice(2), 14);
        Same(new MyStep().Run(1.0), 2.0);
        Same(new MyQuote().Doubled(), 5.0);
        Same(Cases.RatesPrice(1.0), 2.0);
    }

    static void Templates() // B1, B2, W9
    {
        Same(new Interpolator().Evaluate(4.0), 9.0);
        Same(Cases.Interpolate(4.0), 9.0);
        Same(Cases.AnnotatedInterpolate(4.0), 9.0);
        MatrixD m = new(2, 3, 1.5);
        Same(m.Size(), 6L);
        m.Set(1, 2, 4.0);
        Same(m.Add(m).At(1, 2), 8.0);
        Same(m.Layout(), MatrixDOrder.Rows);
        Same(MatrixD.Block(), 4);
        Same(new Samples(3).Size(), 3L);
        Fails<IndexOutOfRangeException>("", () => m.At(9, 9));
    }

    static void Results() // S1, S3, S4
    {
        Fails<ArgumentException>("argument", () => Cases.Fail("argument"));
        Fails<ArgumentException>("range", () => Cases.Fail("range"));
        Fails<IndexOutOfRangeException>("index", () => Cases.Fail("index"));
        Fails<OverflowException>("overflow", () => Cases.Fail("overflow"));
        Fails<NativeException>("logic", () => Cases.Fail("logic"));
        Fails<LibraryError>("library", () => Cases.Fail("library"));
        Fails<BadQuote>("quote", () => Cases.Fail("quote"));
        Check(typeof(NativeException).IsAssignableFrom(typeof(LibraryError))
            && typeof(LibraryError).IsAssignableFrom(typeof(BadQuote)), "bases of the exceptions");
        Same(new Curve().Hash(), -256L);
    }

    public static int Main()
    {
        Variants();
        Nulls();
        ReadOnly();
        Lent();
        Lifetime();
        Members();
        Templates();
        Results();
        Console.WriteLine("ok");
        return 0;
    }
}
