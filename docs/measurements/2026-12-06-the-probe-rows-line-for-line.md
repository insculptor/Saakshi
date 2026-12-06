# The probe's rows, taken out line for line · 2026-12-06

> ⭐ **No new reading.** An earlier emission of the per-body longitudes over the cutover grid
> (`generators/r3_cutover_grid.py`) holds, beside the grid, a probe: at 50 of the grid's instants, 12 bodies read
> under the 8 combinations of three switches, under both configurations, and a control at the same instants. This
> note records one file taken out of that emission by `generators/r3_cutover_probe_extract.py`: every probe and
> control row, and the grid's own rows at the probe's instants, **each row the same line of text it was in the
> emission**. Emitted twice; **byte-identical**. ⛔ This repository holds the extractor and this note. **The file
> is not committed here**: a consumer commits it by its digest.

---

## 0. What this session wrote

| commit | what | CI |
|---|---|---|
| `b263309` | `generators/r3_cutover_probe_extract.py`, `fixture.write_jsonl_lines`, and their tests | `ci` green, run 47698252445 |
| this note | | |

## 1. The emission it reads

| | |
|---|---|
| file | `r3-cutover-longitudes.jsonl`, in the git-ignored `out/` |
| size | 265 738 608 bytes, 375 851 lines |
| sha256 | `c734bc0d20b7af2eaea8bcea3b05d09f32b06e94dd51714c319a8972a0c471f9` |
| generator | `generators/r3_cutover_grid.py` at `cb92fb1` |

Its rows, re-counted on every run and held to its header's own count: `time_conversion` 14 612 ·
`golden_time_argument` 14 · `swiss_file` 175 512 · `moshier_files_absent` 175 512 · `flag_semantics_swiss_file`
4 800 · `flag_semantics_moshier_files_absent` 4 800 · `control_moshier_files_present` 600.

## 2. The selection

Every row of each probe section (`flag_semantics_<configuration>`) and of each control section
(`control_<name>`), and every row of each grid section (`<configuration>`) whose `epoch_id` names one of the
probe's instants, each copied as the same line of text, in the emission's order; no other row. The configurations,
control, bodies, instants (`request.probe.indices`, as `c` and five digits) and switch combinations are read from
the emission's own request.

| section | rows | taken |
|---|---|---|
| `swiss_file` | 600 | at the 50 probe instants × 12 bodies |
| `moshier_files_absent` | 600 | at the 50 probe instants × 12 bodies |
| `flag_semantics_swiss_file` | 4 800 | whole: 50 × 12 × 8 |
| `flag_semantics_moshier_files_absent` | 4 800 | whole: 50 × 12 × 8 |
| `control_moshier_files_present` | 600 | whole: 50 × 12 |

## 3. The file

| | |
|---|---|
| file | `r3-cutover-probe-rows.jsonl`, in the git-ignored `out/` |
| size | 11 180 614 bytes, 11 401 lines (a header and 11 400 rows) |
| sha256 | `2eef283b0294d8f475824f65cb9cf2955062039e290a7be5c474926995f693f1` |
| extractor | `generators/r3_cutover_probe_extract.py` at `b263309` |

The header is new. Its `oracle`, its `request` members (all but `extract`) and its `row_schema` are the emission's,
and the extractor refuses to write unless each renders to the very text the emission's header holds.
`request.extract` adds the emission's path, size, digest, line count, generator and per-section count, the
selection rule, and the instants. `summary` carries the count of each section and the two equalities.

## 4. Two equalities, from the file alone

By `values_bits`, re-proved by `--verify` from the file's own bytes with no emission at hand:

* each probe default reading (no switch) equals the grid's reading of the same call: **1 200 of 1 200**;
* each control reading equals the reading of the configuration that asks the same source
  (`control_moshier_files_present` against `moshier_files_absent`): **600 of 600**.

Both are the equalities the emission's own run reported. ⛔ Nothing here says what a switch does.

## 5. Twice

Emitted twice from `b263309`, the second run into a second directory: **byte-identical** (`cmp`). Each run took
1.6 seconds with a peak memory of 0.67 GB, on macOS arm64, CPython 3.12.11.

A separate reading that shares no code with the extractor found all 11 400 rows among the emission's lines, in
its order, and recomputed both equalities with the same counts.
