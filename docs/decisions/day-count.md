# Keep day_count_fraction non-virtual

**Decision** Keep `datetime::day_count_fraction` final and non-virtual.
Its destructor and both `fraction()` overloads remain non-virtual. XSigmaBind
exposes the existing API through `DATETIME_EXPOSE` without enabling script overrides.

Market stores day-count conventions by value in curves and volatility surfaces.
The existing type preserves those semantics, including equality and hashing.
The separate virtual `day_count` interface is no longer part of the plan.
