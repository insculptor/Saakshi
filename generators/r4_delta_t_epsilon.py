"""The error estimate printed beside Delta T, 1800 to 1950, by the spline's authors' own site.

R4 is the reference for *published external values*: what a publisher prints, recorded as it
was printed. This is the repository's first generator for it.

The source is H.M. Nautical Almanac Office's companion site to Stephenson, Morrison &
Hohenkerk, *"Measurement of the Earth's rotation: 720 BC to AD 2015"*, Proc. R. Soc. A 472:
20160404 (2016), and to its Addendum 2020 (Proc. R. Soc. A 477: 20200776, 2021). Its index
page prints, beside the coefficient files, tables of Delta T evaluated from the spline with a
column headed *"Error estimate epsilon (seconds)"*. Two editions of that page are read:

* ``edition_2020`` -- ``/nao/lvm/``, the Addendum 2020's page;
* ``edition_2016`` -- ``/nao/lvm_original/``, the 2016 paper's page.

From each, exactly one table is transcribed: the one titled ``Delta T (s) : +1800 to +1950``.

⛔ **The live host does not answer this client** (HTTP 503, measured), so both pages are read
from the Internet Archive's unmodified copy (the ``id_`` form of its address), at a fixed
capture, and pinned by sha256. The address of each capture is recorded beside its digest.
⚠ A copy kept by an archive is the archive's observation of the publisher's page; that
distinction is stated in the file, not left to the reader.

⭐ **Every cell is text, exactly as printed.** Year, Delta T and the estimate are written as the
strings the page prints, after its HTML character references are decoded and the layout
spaces at either end of a cell are removed; the cell's source is written beside them, verbatim.
⛔ No number is parsed into a double, rounded, interpolated or converted. A reader wanting a
value at an epoch between two printed years chooses its own rule; this file states only what
the page prints, and whether the page says what the estimate is (counts of the words a
statement of a standard deviation would use, measured over the page's text).

⛔ **Refused:** a page whose digest differs from the one pinned; a title found other than once;
a table without the estimate's heading or its column heads; a row whose cells are not three
per column group; a cell outside its printed shape; a column whose years do not advance by
exactly one year per row.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import html
import re
import sys
import time
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from saakshi.acquisition import USER_AGENT, AcquisitionError, retrieve  # noqa: E402
from saakshi.fixture import Generator, Header, describe_reserved_names, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/r4_delta_t_epsilon.py"
VALUES_PATH = "r4/r4-delta-t-epsilon.jsonl"
ACQUISITION_PATH = "r4/r4-delta-t-epsilon-acquisition.jsonl"
CACHE_SUBDIRECTORY = "r4-delta-t-epsilon"

PUBLISHER = "H.M. Nautical Almanac Office (UK Hydrographic Office)"
ARCHIVE = "Internet Archive, Wayback Machine (the unmodified-copy address form, id_)"

#: The two pages, each at one capture, pinned by the sha256 of the bytes the archive served.
EDITIONS: tuple[dict[str, str], ...] = (
    {
        "section": "edition_2020",
        "page": "http://astro.ukho.gov.uk/nao/lvm/",
        "capture": "20220317133716",
        "url": "http://web.archive.org/web/20220317133716id_/http://astro.ukho.gov.uk/nao/lvm/",
        "sha256": "d00c7296873b621dbec43831694ff67fe2eb2bea3d793f3a56514d93c6f8f058",
        "edition": "the Addendum 2020's page (its coefficient file: Table S15 v2020)",
    },
    {
        "section": "edition_2016",
        "page": "http://astro.ukho.gov.uk/nao/lvm_original/",
        "capture": "20200805024108",
        "url": "http://web.archive.org/web/20200805024108id_/http://astro.ukho.gov.uk/nao/lvm_original/",
        "sha256": "6f20deec14dfd3f97099f45c634e43b612a61f8b81347f6ad4cb4a7efa789169",
        "edition": "the 2016 paper's page (its coefficient file: Table S15)",
    },
)

TITLE = "ΔT (s) : +1800 to +1950"
EPSILON_HEADING = "Error estimate ε (seconds)"
COLUMN_HEADS = ("Year", "ΔT", "ε") * 3
#: The page's own words about this table, required once in each edition's text.
STATED = ("The spline that has been fitted to the observations has been evaluated every year from 1800 to 1950. "
          "ΔT is given to the nearest 0.1 seconds from 1800 to 1850 and to 0.01 seconds to 1950.")
#: Words a statement of what the estimate is would use; each is counted over the page's text.
STATEMENT_WORDS = ("standard deviation", "standard error", "sigma", "σ", "1-sigma", "one sigma",
                   "confidence", "interpolat")

_YEAR = re.compile(r"^\+\d{4}\.0$")
_DELTA_T = re.compile(r"^(?:[+−]\d+\.\d{1,2}|0\.0{1,2})$")
_EPSILON = re.compile(r"^±\d+(?:\.\d+)?$")

_HEAD_TABLE = re.compile(r'<table class="DTTableHead">(.*?)</table>', re.I | re.S)
#: The value table follows its heading directly, inside at most the page's scrolling wrapper. Its class is
#: ``DTTable``, except in the 2016 edition, which names this one table ``sDTTable`` (measured).
_BODY_TABLE = re.compile(r'\s*(?:<div class="scroll">\s*)?<table class="s?DTTable">(.*?)</table>', re.I | re.S)
_TR = re.compile(r"<tr>(.*?)</tr>", re.I | re.S)
_CELL = re.compile(r"<t([dh])(?: [^>]*)?>(.*?)</t\1>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")


class Refusal(Exception):
    pass


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", fragment))).strip()


def _printed(cell_source: str) -> str:
    """A cell as printed: references decoded, layout spaces at either end removed, nothing else."""
    if _TAG.search(cell_source):
        raise Refusal(f"a cell holds markup: {cell_source!r}")
    return html.unescape(cell_source).strip()


def page_text(page: str) -> str:
    return _text(page)


def statement_counts(page: str) -> dict[str, int]:
    low = page_text(page).lower()
    return {word: low.count(word.lower()) for word in STATEMENT_WORDS}


def transcribe(page: str, *, section: str) -> list[dict]:
    """Every printed cell of the one table titled TITLE, in page order."""
    heads = [m for m in _HEAD_TABLE.finditer(page)
             if [_text(c) for _, c in _CELL.findall(m.group(1))][:1] == [TITLE]]
    if len(heads) != 1:
        raise Refusal(f"{section}: the title {TITLE!r} heads {len(heads)} tables, not one")
    head = heads[0]
    texts = [_text(c) for _, c in _CELL.findall(head.group(1))]
    if texts[1:2] != [EPSILON_HEADING]:
        raise Refusal(f"{section}: the estimate's heading is {texts[1:2]!r}, not {EPSILON_HEADING!r}")
    if tuple(texts[2:]) != COLUMN_HEADS:
        raise Refusal(f"{section}: the column heads are {texts[2:]!r}")
    body = _BODY_TABLE.match(page, head.end())
    if body is None:
        raise Refusal(f"{section}: no value table follows the heading")
    if page_text(page).count(STATED) != 1:
        raise Refusal(f"{section}: the page's sentence about this table is not found once")
    rows: list[dict] = []
    columns: dict[int, list[str]] = {}
    for table_row, tr in enumerate(_TR.findall(body.group(1)), start=1):
        cells = _CELL.findall(tr)
        if len(cells) != 9 or any(kind.lower() != "d" for kind, _ in cells):
            raise Refusal(f"{section}: row {table_row} has {len(cells)} cells, not nine data cells")
        for column in range(3):
            source = [c for _, c in cells[3 * column:3 * column + 3]]
            year, delta_t, epsilon = (_printed(s) for s in source)
            for value, shape, what in ((year, _YEAR, "year"), (delta_t, _DELTA_T, "delta_t"),
                                       (epsilon, _EPSILON, "epsilon")):
                if not shape.match(value):
                    raise Refusal(f"{section}: row {table_row} column {column + 1}: {what} {value!r} is not "
                                  f"in its printed shape")
            columns.setdefault(column + 1, []).append(year)
            rows.append({"section": section, "table_row": table_row, "column": column + 1, "year": year,
                         "delta_t": delta_t, "epsilon": epsilon, "cell_source": source})
    if not rows:
        raise Refusal(f"{section}: the value table has no rows")
    for column, years in columns.items():
        steps = {Decimal(b) - Decimal(a) for a, b in zip(years, years[1:])}
        if steps != {Decimal(1)}:
            raise Refusal(f"{section}: column {column}'s years do not advance by one year per row")
    return rows


def read(edition: dict[str, str], *, cache: Path, from_cache: bool) -> tuple[str, dict]:
    path = cache / CACHE_SUBDIRECTORY / f"{edition['sha256']}.html"
    if from_cache:
        if not path.is_file():
            raise Refusal(f"{path}: no kept copy; a cache read cannot stand in for a retrieval")
        payload = path.read_bytes()
        record = {"url": edition["url"], "resource_sha256": hashlib.sha256(payload).hexdigest(),
                  "resource_bytes": len(payload)}
    else:
        got = retrieve(edition["url"], cache=path, expected_sha256=edition["sha256"])
        payload = got.payload
        record = got.as_record()
        record["acquired_on"] = today()
    digest = hashlib.sha256(payload).hexdigest()
    if digest != edition["sha256"]:
        raise Refusal(f"{edition['url']}: sha256 {digest} is not the pinned {edition['sha256']}")
    try:
        return payload.decode("utf-8"), record
    except UnicodeDecodeError as exc:
        raise Refusal(f"{edition['url']}: not UTF-8 ({exc})") from exc


def build_header(rows: list[dict], *, generator, pages: dict[str, str]) -> Header:
    return Header(
        fixture_kind="numeric_pin", reference="R4", generator=generator, generated=today(),
        title="Delta T and its printed error estimate, every year 1800 to 1950, as the spline's authors' site prints "
              "them, in two editions",
        oracle={
            "publisher": PUBLISHER,
            "works": [
                "Stephenson, Morrison & Hohenkerk (2016), Proc. R. Soc. A 472: 20160404, doi 10.1098/rspa.2016.0404",
                "Morrison, Stephenson, Hohenkerk & Zawilski (2021), Addendum 2020, Proc. R. Soc. A 477: 20200776, "
                "doi 10.1098/rspa.2020.0776",
            ],
            "read_through": ARCHIVE,
            "pages": [{"section": e["section"], "page": e["page"], "capture": e["capture"], "url": e["url"],
                       "sha256": e["sha256"], "edition": e["edition"]} for e in EDITIONS],
            "table_title": TITLE,
            "estimate_heading": EPSILON_HEADING,
            "column_heads": list(COLUMN_HEADS),
            "stated_on_the_page": STATED,
            "statement_word_counts": [{"section": e["section"], "counts": [
                {"word": word, "count": count} for word, count in statement_counts(pages[e["section"]]).items()]}
                for e in EDITIONS],
        },
        request={"user_agent": USER_AGENT, "pages": [{"url": e["url"], "sha256": e["sha256"]} for e in EDITIONS],
                 "one_at_a_time": True},
        classification={e["section"]: {"class": "reference_only"} for e in EDITIONS},
        budget_row=None,
        row_schema={
            "table_row": "the row of the page's value table, from 1",
            "column": "the column group, 1 to 3, left to right; each prints Year, Delta T, epsilon",
            "year": "the printed year, as printed",
            "delta_t": "the printed Delta T, seconds, as printed (U+2212 is the page's minus)",
            "epsilon": "the printed error estimate, seconds, as printed (U+00B1 is the page's plus-minus)",
            "cell_source": "the three cells' HTML source, verbatim",
        },
        summary={"rows": len(rows), "per_section": {e["section"]: sum(1 for r in rows if r["section"] == e["section"])
                                                     for e in EDITIONS}, "host": host_record()},
        notes=[
            "⭐ Every value is the page's printed text. Nothing is parsed into a number, rounded or interpolated.",
            "⚠ The column is headed 'Error estimate'. Whether that estimate is one standard deviation is stated "
            "nowhere in the table or its heading; statement_word_counts records what the page's whole text holds.",
            "⚠ The page's last value row repeats the first year of the next column group (1850.0, 1900.0); both "
            "printings are kept, each at its own row and column.",
            "⚠ Both pages are the archive's unmodified copies at the captures named; the publisher's live host "
            "answered this client with HTTP 503.",
        ],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cache", default=HERE.parent / "cache", type=Path)
    parser.add_argument("--from-cache", action="store_true", help="read the copies a live run kept; send nothing")
    args = parser.parse_args(argv)
    generator = generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    values_path, record_path = args.out / VALUES_PATH, args.out / ACQUISITION_PATH
    for path in (values_path, record_path):
        if path.exists():
            raise Refusal(f"{path} exists; a record is never overwritten")
    pages: dict[str, str] = {}
    records: list[dict] = []
    rows: list[dict] = []
    for i, edition in enumerate(EDITIONS):
        if i and not args.from_cache:
            time.sleep(3)
        page, record = read(edition, cache=args.cache, from_cache=args.from_cache)
        pages[edition["section"]] = page
        records.append({"finding": "retrieval", "section": edition["section"], **record})
        rows += transcribe(page, section=edition["section"])
    kind = "cache_read" if args.from_cache else "live_request"
    written = write_jsonl(values_path, build_header(rows, generator=generator, pages=pages), rows)
    values_sha256 = hashlib.sha256(values_path.read_bytes()).hexdigest()
    record_header = Header(
        fixture_kind="provenance_record", reference="instrument", generator=generator, generated=today(),
        title="How the two pages of printed Delta T error estimates were obtained",
        oracle={"implementation": "python urllib.request", "python": host_record()["python"],
                "user_agent": USER_AGENT, "retrieval_kind": kind,
                "values_file": {"path": VALUES_PATH, "sha256": values_sha256}},
        attests="the address each page was requested from, the address that answered, the digest and size of the "
                "bytes received, the date of the request, and whether this record was made from live requests or "
                "from the copies kept",
        authority={"held_by": "this instrument, as the party that performed the requests or read the copies it kept",
                   "kind": "direct observation of network retrievals, or a read of the copies kept of them",
                   "scope": "what this client received from the archive's address on that date; not that the "
                            "publisher served those bytes"},
        record_date=today(),
        row_schema={"finding": "retrieval", "section": "the edition the page is",
                    "url": "the address requested", "resource_sha256": "the digest of the bytes received",
                    "resource_bytes": "their length", "acquired_on": "the date of a live request"},
        summary={"host": host_record(), "retrieval_kind": kind},
    )
    write_jsonl(record_path, record_header, records)
    print(f"wrote {written} rows -> {values_path} (sha256 {values_sha256[:16]}...); record ({kind}) -> {record_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, AcquisitionError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
