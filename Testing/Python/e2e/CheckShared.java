// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

import xsb.demo.Circle;
import xsb.demo.ShapeRegistry;
import xsb_second.Second;

/** Two jars that use one copy of the demo library. */
public final class CheckShared {
    public static void main(String[] args) {
        ShapeRegistry.registerShape("SHARED", new Circle(2.0));
        if (!Second.seesShape("SHARED") || Second.seesShape("OTHER")) {
            throw new AssertionError("the jars do not share the demo library's state");
        }
        ShapeRegistry.unregisterShape("SHARED");
        System.out.println("ok");
    }
}
