"""R7 — the frame of date at whole seconds of UTC: the IAU SOFA library at the TT that a values file gives.

The values file is ``r1_moon_at_labels.py``'s, read by its digest: every row has its label of UTC, its TDB instant and
its TT in two parts, worked out there from the label. This program hands those two parts, unchanged, to the driver of
``r7_frame_of_date.py`` and writes down the bias-precession-nutation matrix, the nutation, and the mean and the true
obliquity at each instant.

* ⭐ The pins, the build's identity, the driver, the held answers and the rows are ``r7_frame_of_date.py``'s, by import;
  ⛔ that file is not changed for this one. New here is what the header says of the time argument: from UTC.
* ⛔ No conversion between time scales is made here.
* ⛔ ``reference_only``, no budget row. ⛔ **Recorder, never explainer.**

Usage (a clean tree):
    python generators/r7_frame_at_labels.py --values FILE --values-sha256 HEX --sofa-build DIR --sofa-source DIR
        --sofa-tarball FILE --licence FILE --terms-page FILE --out FILE
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import r7_frame_of_date as frame  # noqa: E402
from r7_frame_of_date import Refusal  # noqa: E402

from saakshi.fixture import Header, describe_reserved_names, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/r7_frame_at_labels.py"
VALUES_SCRIPT = "generators/r1_moon_at_labels.py"
SECTIONS = frame.FRAME_SECTIONS


def time_argument(values_sha256: str) -> dict:
    return {"scale": "TT", "from": "UTC", "conversion": "leap_seconds_plus_32_184_s",
            "instants": {"file_sha256": values_sha256,
                         "produced_by": f"{VALUES_SCRIPT}: the TT parts on the rows of the values file it wrote, read by "
                                        "that file's digest"}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--values", "--sofa-build", "--sofa-source", "--sofa-tarball", "--licence", "--terms-page", "--out"):
        parser.add_argument(name, required=True, type=Path)
    parser.add_argument("--values-sha256", required=True)
    args = parser.parse_args(argv)
    generator = generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    if args.out.exists():
        raise Refusal(f"{args.out} exists; a record is never overwritten")
    for path, pin, what in ((args.sofa_tarball, frame.TARBALL_SHA256, "the distribution"),
                            (args.licence, frame.LICENCE_SHA256, "the licence text"),
                            (args.terms_page, frame.TERMS_PAGE_SHA256, "the terms page")):
        if frame.sha256_file(path) != pin:
            raise Refusal(f"{what} is not the one read and pinned; read it again first")
    build = frame.read_build(args.sofa_build, args.sofa_source)
    grid, source = frame.grid_instants(args.values, args.values_sha256)
    header = json.loads(args.values.read_text(encoding="utf-8").splitlines()[0])
    if header["generator"]["script"] != VALUES_SCRIPT:
        raise Refusal(f"the values file is not one of {VALUES_SCRIPT}")
    instants = frame.given_tt(args.values, args.values_sha256, grid)
    with tempfile.TemporaryDirectory() as work:
        binary, driver = frame.build_at_tt_driver(args.sofa_build, args.sofa_source, Path(work))
        answers = frame.run_at_tt_driver(binary, instants)
    header = Header(
        fixture_kind="numeric_pin", reference="R7", generator=generator, generated=today(),
        title="The frame of date by the IAU 2006/2000A models at whole seconds of UTC, by the IAU SOFA library",
        oracle={
            "implementation": "sofa",
            "library": "IAU SOFA (Standards of Fundamental Astronomy), C",
            "release": f"SOFA-Issue {frame.RELEASE}",
            "distribution": {"file": "sofa_c-20231011.tar.gz", "sha256": frame.TARBALL_SHA256,
                             "url": "https://www.iausofa.org/s/sofa_c-20231011tar.gz"},
            "licence": {"text": "doc/copyr.lis of the distribution", "sha256": frame.LICENCE_SHA256,
                        "terms_page": {"url": "https://www.iausofa.org/terms-and-conditions",
                                       "sha256": frame.TERMS_PAGE_SHA256}},
            "routines": {s: frame.AT_TT_ROUTINES[s] for s in SECTIONS},
            "time_argument": time_argument(args.values_sha256),
            "matrix": {**frame.MATRIX_TOKENS, "element_order_words": frame.MATRIX["element_order"],
                       "sense_words": frame.MATRIX["sense"], "where_stated": frame.MATRIX["where_stated"]},
            "build": build, "driver": driver,
            "acknowledgement": ("Software Routines from the IAU SOFA Collection were used. Copyright © International "
                                "Astronomical Union Standards of Fundamental Astronomy (http://www.iausofa.org)"),
            "host": host_record(),
        },
        request={"instants": {"rule": "the distinct TDB instants of the values file named, by its digest", **source},
                 "time_argument": {"rule": "each instant's two-part TT exactly as the file named gives it; ⛔ no "
                                           "conversion between time scales is made here",
                                   "file_sha256": args.values_sha256},
                 "calls": "one fresh child: the driver, compiled from the committed source against the build named"},
        classification={s: {"class": "reference_only"} for s in SECTIONS},
        section_units={s: {"value": list(frame.AT_TT_UNITS[s])} for s in SECTIONS},
        row_schema={"section": " | ".join(SECTIONS), "epoch_id": "e<index>, the instant's position in ascending order",
                    "jd_tdb": "the instant, TDB Julian date — ⚠ display; `jd_tdb_bits` is the value",
                    "tt_parts": "the two-part TT every model received — ⚠ display; `tt_parts_bits` is the value",
                    "value": "the routine's return, one list element per component, each in `section_units`; the matrix "
                             "as `oracle.matrix` declares",
                    "formed_as": "true_obliquity: the one addition that forms it"},
        summary={"rows_by_section": {s: len(instants) for s in SECTIONS}, "instants": len(instants)},
        notes=["⛔ Recorder, never explainer.", "⛔ reference_only, with no band and no budget row.",
               "⭐ Every model received the two TT parts the named file gives for the instant, unchanged and checked "
               "unchanged in every answer."],
    )
    count = write_jsonl(args.out, header, frame.at_tt_rows(instants, answers, sections=SECTIONS),
                        declared_sections=list(SECTIONS))
    print(f"wrote {count} rows -> {args.out} (sha256 {frame.sha256_file(args.out)[:16]}...)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Refusal as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
