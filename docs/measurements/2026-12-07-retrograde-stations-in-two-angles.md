# Where published retrograde stations fall, in apparent right ascension and in ecliptic longitude · 2026-12-07

> For the 117 retrograde apparitions of Mercury through Saturn in 2009–2027 that the National Astronomical Observatory
> of Japan prints in its *Celestial Phenomena* (two *Stationary* instants each, UT, to the minute; its glossary defines
> the word by right ascension), the publisher's ephemeris service was asked, from the geocentre, where its printed
> apparent right ascension and its printed ecliptic-of-date longitude turn: `generators/r1_retrograde_stations.py`.
> **At all 234 stations the published minute is one of the minutes at which the printed right ascension is extremal.**
> The longitude turns up to about two and a half days away. Emitted twice; **byte-identical**. ⛔ No station is compared
> with a model and no verdict is written. ⛔ **The file is not committed here**: a consumer commits it by its digest.

---

## 0. What this session wrote

| commit | what | CI |
|---|---|---|
| `79bb9b4` | `generators/r1_retrograde_stations.py`; an optional canonical form on the grid's live and cached readers (without it, unchanged); their tests | `ci` green, run 47843879436 |
| this note | and the README's entries | |

## 1. What was asked

| | |
|---|---|
| apparitions | 117 (Mercury 60, Venus 12, Mars 9, Jupiter 17, Saturn 19), 2009–2027: the transcription's, read by its digest; every published instant *(c) NAOJ, Ephemeris Computation Office, Celestial Phenomena* |
| targets | the geocentric grid's: `199`, `299` (body centres); `4`, `5`, `6` (system barycentres) |
| centre | `500@399` (geocentre), airless |
| quantities | `2` (apparent RA, true equator and equinox of date) and `31` (ecliptic-of-date longitude), `ANG_FORMAT='DEG'`, `EXTRA_PREC='YES'` |
| times | `TIME_TYPE='UT'`, calendar, to the second; sent with a space, never a 'T'; spaces as %20 |
| coarse lattice | 6 h, over each body's first published station − 90 d to its last + 90 d, in blocks of ≤ 7 300 instants |
| fine lattice | whole minutes over both angles' coarse brackets (each coarse plateau ± 6 h); one request per station unless its two brackets lie more than 3 d apart |

## 2. How a station is located

* ⭐ **A plateau, never an interpolation.** The run of lattice instants printing a bracket's extreme value. Printing is
  monotone; where the angle has one extremum in the bracket, the instants printing the extreme value are exactly those
  at which it lies beyond one threshold, an interval holding the extremum. ⇒ the extremum lies strictly between the
  instants either side of the plateau (`before.ut`, `after.ut` in each row).
* ⛔ Held on every bracket, or nothing is written: one run; the printed angle never moves away from the plateau on its
  way in, nor back toward it on its way out; the plateau at neither end of the bracket.
* ⭐ **Nothing is assumed about how far the longitude station lies from the published one.** On the coarse lattice
  every local extremum of each angle is found and paired in order (a maximum, then the next minimum). Each published
  apparition must overlap exactly one pair of each angle, and no pair inside the published years may overlap none.
* ⚠ **Resolution is the printed decimals**: nine for right ascension (about 4 µas), seven for longitude (about 0.4
  mas). A slow body's longitude prints one value for many minutes, so its plateau is long; the longitude printed there
  is unaffected.
* ⛔ **The printed rate of right ascension (quantity 3) is not read.** On 2026-12-07, at Saturn's system barycentre
  around 2026-07-27, it crossed zero near 20:59 UT, while the right ascension the same responses printed was extremal
  at 23:08–23:10 (the published instant is 23:09).

## 3. What the service answered

* **254 requests** (20 coarse, 234 fine: no station's two brackets lay more than three days apart), one at a time,
  ≥ 2 s apart, on 2026-12-07; no retry. Every answer: interface 1.2, `DE441` for target and centre, Earth-orientation
  file `eop.261204.p270302` (data to 2026-12-04, predictions to 2027-03-01), and one statement of each column's
  meaning, quoted into the header.
* ⚠ The service's own TIME statement: after the next leap-second date, *"the last known leap-second is used as a
  constant over future intervals"*; and past its predictions the Earth-orientation values are held constant. Both
  touch the 2027 stations; neither is assessed here.
* Matching: every published apparition overlapped exactly one backward span of each angle. Mercury's coarse lattice
  left one unpaired extremum at each end (outside the published span); no other span fell outside it.

## 4. What the file records (per body; derived values are differences of printed values)

| body | stations | published minute on the right-ascension plateau | published − plateau (min) | longitude − right ascension, over plateaus (min) | longitude plateau (minutes printing one value) |
|---|---:|---:|---|---|---|
| Mercury | 120 | 120 | 0 … 0 | −666 … +1 771 | 1–4 |
| Venus | 24 | 24 | 0 … +1 | −213 … +3 561 | 1–6 |
| Mars | 18 | 18 | −1 … +1 | −2 573 … +614 | 2–10 |
| Jupiter | 34 | 34 | −1 … +1 | −954 … +55 | 1–23 |
| Saturn | 38 | 38 | −2 … +1 | −1 681 … +166 | 4–32 |

| body | apparitions | arc in longitude (deg): min · max · mean | longitude backward span (d, plateau midpoints): min · max | published span (d): min · max |
|---|---:|---|---|---|
| Mercury | 60 | 8.5851710 · 16.3112793 · 13.4354 | 19.7594 · 24.2240 | 19.6389 · 24.6361 |
| Venus | 12 | 15.4134212 · 16.5044008 · 16.0116 | 40.9240 · 43.0240 | 39.8590 · 44.1701 |
| Mars | 9 | 10.6080942 · 19.5024054 · 16.9801 | 61.7087 · 81.1247 | 60.8528 · 81.4910 |
| Jupiter | 17 | 9.8337904 · 10.0690411 · 9.9590 | 117.5201 · 123.5118 | 117.7472 · 123.7542 |
| Saturn | 19 | 6.6066667 · 6.8598411 · 6.7105 | 136.3323 · 141.3903 | 135.9708 · 141.4083 |

* ⚠ The targets for Mars, Jupiter and Saturn are system barycentres. On the probe (2026-12-07), around 2026-07-27
  the printed right ascension of Saturn's body centre (`699`) was extremal at 23:04–23:05 UT, its barycentre's at
  23:08–23:10 (published: 23:09); around 2025-11-11, Jupiter's body centre (`599`) at 19:54–19:55, its barycentre's
  at 19:53–19:54 (published: 19:54). The body centres were not read in the run.
* ⚠ The published instants carry a minute's printing; whether the publication rounds or truncates is not stated.

## 5. The file

| | |
|---|---|
| file | `service/r1-retrograde-stations.jsonl`, in the git-ignored `out/` |
| size | 612 225 bytes, 352 lines (a header, 234 station rows, 117 apparition rows) |
| sha256 | `86fdd34d9a60cd949c23c2aa0de7f0aa5c087337e355b673ca30bf2ca52d7771` |
| generator | `generators/r1_retrograde_stations.py` at `79bb9b4` |
| input | the transcription, sha256 `af2f74b498570af93b14a799a00c1b0aaee59112caeb9f98f3917efbaad994c8` |
| header | `fixture_kind` `numeric_pin`, `reference` `R1`, sections `station` and `apparition` `reference_only`, **no budget row**; units in `row_schema` (degrees and minutes are outside the closed unit set) |
| record | `service/r1-retrograde-stations-acquisition.jsonl`: live `04502565b6f82cd85c88f148d7360fde5f1519733e78528289baae051aea0507`, cache read `67aca49711b738b649d22558961b1749da96273fa5425765ec9ea51334968518` |

Every published instant is *(c) NAOJ, Ephemeris Computation Office, Celestial Phenomena*.
