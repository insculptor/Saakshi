# Body centres from their own system barycentres, one solution per answer · 2026-12-06

> The publisher's ephemeris service was asked for the geometric state of four planets' body centres, each from its
> own system's barycentre, at the 507 instants of an earlier geocentric values file read by its digest:
> `generators/r1_centres_in_system.py`. **Every answer named one solution for the body and the barycentre alike,
> the one the probe had read for that pair.** Two pairs are not here: on the probe each was answered from two
> solutions. Emitted twice; **byte-identical**. ⛔ Nothing is differenced, and nothing here says why the service
> names what it names. ⛔ **The file is not committed here**: a consumer commits it by its digest.

---

## 0. What this session wrote

| commit | what | CI |
|---|---|---|
| `7ca4eae` | `generators/r1_centres_in_system.py`; an optional table of centres on the grid's `query_for` and `hold` (without it, the geocentre alone, as before); their tests; the README | `ci` green, run 47709831746 |
| this note | | |

## 1. What was asked

| | |
|---|---|
| pairs | `599` from `500@5`, `799` from `500@7`, `899` from `500@8`, `999` from `500@9` |
| correction | `VEC_CORR='NONE'` (geometric) |
| everything else | the geocentric grid's common query, by import: ICRF, `REF_PLANE='FRAME'`, AU-D, TDB, `VEC_DELTA_T='NO'`, CSV, `FRACSEC` |
| instants | 507, set `cd1942dbc8c0805a1285609bfd18f6d09ae58fc4cd1832736d163e37765d7fd1`, read from `r1-geocentric-vectors.jsonl` sha256 `2ee80a241c9687f63a6eafaa4c954f224e8c163222e64059b826346cfba7f81d` (`generators/r1_geocentric_vectors.py` at `41ceeac`) |
| requests | 28 (4 pairs × 7 lists of ≤ 75 instants), one at a time, ≥ 2 s apart; no retry was needed |
| acquired | 2026-12-06, interface 1.2; no answer named an Earth-orientation file |

Not asked (`request.absent` in the header), each with its probe answer's payload digest:

| pair | named on the probe | payload sha256 |
|---|---|---|
| `499` from `500@4` | `mar099` / `DE441` | `04d0cfdc0ab7cf55968a935cd3d242e27fcba77b61859422f98f824fd6131e23` |
| `699` from `500@6` | `sat441l` / `DE441` | `e44f854584cc4506e054ede21a8018e02b7a5592132d3d4931b0b338520a152c` |

## 2. The solutions named

| pair | target / centre, on every one of its 7 answers | probe payload sha256 |
|---|---|---|
| `599` from `500@5` | `jup365_merged` / `jup365_merged` | `c7eb7444a150626f1c3357aa460823ec09a85830c2c159482ed543d3e81a1625` |
| `799` from `500@7` | `ura184_merged` / `ura184_merged` | `d19d480a0411f2070be034dcba49b7f62791f88762488ff2ddefe9c9924c8cc2` |
| `899` from `500@8` | `nep098_merged` / `nep098_merged` | `d0d62c1fff47efa8c598ce21c370c80d73a1a59c149d90749d58919c9a17f2d8` |
| `999` from `500@9` | `plu060_merged` / `plu060_merged` | `d206cf9a5f493e8742db27e8ad53aa15c864620c7b45afb4a3cd24148b1340b8` |

Each answer was held, before the next was sent, to that one name for both points, to the barycentre's echo
(`Center body name: … (<n>)`, `Center-site name: BODY CENTER`), and to every check the geocentric grid holds its own
answers to: interface, target echo, stated frame, units and format, the NONE output type and paragraph, the TDB
sentence, the columns, the line count and every instant's echo, bit for bit.

## 3. The file

| | |
|---|---|
| file | `service/r1-centres-in-system.jsonl`, in the git-ignored `out/` |
| size | 2 346 859 bytes, 2 029 lines (a header and 2 028 rows: 507 per pair) |
| sha256 | `6b83fb137a4bcc45dd552b72d6db9a1507762cfbb4c178fe92b708b04893ed51` |
| generator | `generators/r1_centres_in_system.py` at `7ca4eae` |
| header | `fixture_kind` `numeric_pin`, `reference` `R1`, one section `state_none` `reference_only`, `section_units` written, **no budget row** |
| record | `service/r1-centres-in-system-acquisition.jsonl`: live `4f4eb841bd90dec4e48e103161e69b83db2f98721428c862d0c6a304708e68fc`, cache read `56deb228b636bef1d639c52b626110e6a68e040d4c12745a25d8071f14d7ae8d` |

## 4. Twice

Emitted live, then from the copies the live run kept (nothing sent): the two values files are **byte-identical**
(`cmp`). The two acquisition records differ only as a live request and a cache read do.

A separate reading of the values file alone, sharing no code with the generator, found 507 rows for each pair, every
row naming its pair's one solution for both points and the barycentre asked, every instant bit-identical to the
source file's, and none for `499` or `699`.
