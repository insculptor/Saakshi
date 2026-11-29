# The record boundaries that lay four weeks past J2000

> Date: **2026-11-29** · Generator: `r2_kernel_states.py`
> Host: one workstation, `arm64` macOS, CPython 3.12.11, jplephem 2.23, spiceypy 8.2.0 (CSPICE N0067)
> ⛔ This page corrects a claim made on `2026-08-04-kernel-readers.md`, which is left as it was written.

The kernel-state grid has three strata drawn from record boundaries: the boundary itself, the
adjacent double either side of it, and the record midpoint after it. `2026-08-04-kernel-readers.md`
describes them as *"record boundaries and one ULP either side of them, record midpoints"*.

⛔ **None of them was.** Every row in those three strata — 1 080 of the 2 646 rows in each file
the generator has written — lay between 26 and 30 days after J2000, at a fractional record index.

---

## 1. What the rows were

The boundaries come from the segment with the shortest record interval. Its start and its
interval were taken from the reader's `load_array`, which answers in a **Julian date** and in
**days**, and were added as though both were **seconds past J2000**, like every other epoch in the
grid. So boundary *k* came out as `JD_start + 4k` "seconds".

| | `de440s.bsp` | `de440.bsp` |
|---|---|---|
| shortest segment | Moon relative to the Earth–Moon barycentre, 4-day records | the same |
| records in it | 27 400 | 100 448 |
| the "boundary" epochs written | 2 396 756.5 s … 2 506 348.5 s | 2 287 188.5 s … 2 396 780.5 s |
| as a Julian date | 2451572.740 … 2451574.009 | 2451571.472 … 2451572.741 |
| as a record index of that segment | 13 705.060 … 13 705.377 | 41 096.743 … 41 097.060 |

⭐ Not one is an integer, so not one row was on a boundary, and the "one ULP either side" rows were
one ULP either side of a number that was not a boundary either. The midpoints were two
"seconds" — not two days — past those numbers.

⚠ **The values in those rows were never wrong.** Each is a correct state at the epoch the row
states, read by both readers; it is the stratum's name that was false. A reader judged against
those rows was judged at 20 epochs within two days of each other, none of them at an edge.

⚠ **Nothing in the file could show it.** A row carried its stratum's name and its epoch, and no
file carried the grid the stratum was drawn from, so nobody could check one against the other
without re-reading the kernel. Nor did a test place a single row.

## 2. What changed

* The start and interval are converted to seconds once, and the segment is **refused** unless its
  records tile it exactly — its first record starts where the segment does, and its last ends
  where the segment does. A boundary that is not exact is not a boundary.
* The boundary indices are **derived from the segment's record count**: 1, 2, `records // 4 + 1`,
  `records // 2` and `records - 1`. Over `de440s.bsp` that is exactly the old literal
  `(1, 2, 6851, 13700, 27399)`, so its row ids do not move; over `de440.bsp` it is
  `(1, 2, 25113, 50224, 100447)`, where the literal would have sampled the first 27 % of the file
  only. Fewer than five distinct interior boundaries is refused.
* The grid is written into the request block (`record_boundaries`: the segment, its start and
  interval in seconds, its record count, the indices and the rule), so a reader can check that a
  `boundary_k<k>` row lies at `init_et_seconds + k * interval_seconds`.
* The `regenerate` line names the file actually verified, not `de440s.bsp` always.

The span-edge, J2000 and spread strata are unchanged, bit for bit.

## 3. How it was found, and the control

Before re-running the grid over the longer file, its boundary epochs were laid beside that
file's record count. The control is the row ids: the derived rule had to give back the old
literal over the shorter file, and it does. Each check the change adds was disarmed in turn in a
scratch copy, and the new tests went red every time (13 of 13).

## 4. What this does not establish

* ⛔ One platform. The epochs are exact integers and exact half-intervals, so they are the same
  on any platform; the states at them, and the two readers' agreement, are measured here only.
* ⛔ Files already written keep their record strata as written. Which of them is replaced is the
  consumer's decision, not this repository's.
