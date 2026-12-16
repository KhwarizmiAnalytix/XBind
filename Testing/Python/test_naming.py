# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

from xsigma_bind.model import naming


def test_case_conversions() -> None:
    assert naming.pascal("day_count_fraction") == "DayCountFraction"
    assert naming.pascal("Date") == "Date"
    assert naming.camel("is_business_day") == "isBusinessDay"
    assert naming.csharp_interface("calendar") == "ICalendar"
    assert naming.strip_member_suffix("holidays_") == "holidays"


def test_enum_names() -> None:
    assert naming.enum_class_name("frequency_enum", set()) == "Frequency"
    assert (
        naming.enum_class_name("day_count_fraction_enum", {"DayCountFraction"})
        == "DayCountFractionType"
    )


def test_identifiers() -> None:
    assert naming.identifier("datetime::date") == "datetime__date"
    assert naming.header_id("calendar/calendar.h") == "calendar__calendar_h"
    assert naming.operator_symbol("operator==") == "=="
    assert naming.operator_symbol("operator bool") is None
