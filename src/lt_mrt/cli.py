"""Command line for LT MRT."""
from __future__ import annotations

import argparse
import csv
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Iterable, Optional

from lt_mrt import __version__
from lt_mrt.checker import LIVE, REMOVED, GoogleMapsReviewChecker, ReviewCheckResult

CSV_FIELDS = ["original_link", "status", "final_url", "http_code", "note"]
DEFAULT_PAUSE_SEC = 0.4


def load_links(path: Path) -> list[str]:
    links: list[str] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip().strip('"').strip("'").strip(",")
        if line.startswith("http://") or line.startswith("https://"):
            links.append(line)
    return links


def check_links(
    links: Iterable[str],
    out_csv: Optional[Path] = None,
    pause_sec: float = DEFAULT_PAUSE_SEC,
) -> list[ReviewCheckResult]:
    results: list[ReviewCheckResult] = []
    items = list(links)
    with GoogleMapsReviewChecker() as checker:
        for index, link in enumerate(items, 1):
            print(f"[{index}/{len(items)}] {link}", flush=True)
            started = time.time()
            result = checker.check(link)
            shown = (result.final_url or "")[:120]
            print(
                f"  -> {result.status} ({time.time() - started:.1f}s) final={shown}",
                flush=True,
            )
            results.append(result)
            if index < len(items) and pause_sec > 0:
                time.sleep(pause_sec)

    if out_csv is not None:
        out_csv.parent.mkdir(parents=True, exist_ok=True)
        with out_csv.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
            writer.writeheader()
            for result in results:
                writer.writerow(asdict(result))
        print(f"Saved: {out_csv.resolve()}", flush=True)
    return results


def run(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lt-mrt",
        description="Check whether Google still shows a Maps review, or says it is gone.",
    )
    parser.add_argument("input", nargs="?", help="Text file with one URL per line")
    parser.add_argument("output", nargs="?", help="Output CSV (default: <input>_results.csv)")
    parser.add_argument("--url", help="Check a single URL")
    parser.add_argument("--pause", type=float, default=DEFAULT_PAUSE_SEC, help="Seconds between checks")
    parser.add_argument("--version", action="version", version=f"lt-mrt {__version__}")
    args = parser.parse_args(argv)

    if args.url:
        with GoogleMapsReviewChecker() as checker:
            result = checker.check(args.url)
        print(f"status:    {result.status}")
        print(f"final_url: {result.final_url}")
        print(f"http_code: {result.http_code}")
        print(f"note:      {result.note}")
        return 0 if result.status in (LIVE, REMOVED) else 2

    if not args.input:
        parser.print_help()
        return 1

    source = Path(args.input)
    if not source.exists():
        print(f"Input not found: {source}", file=sys.stderr)
        return 1
    links = load_links(source)
    if not links:
        print("No links found.", file=sys.stderr)
        return 1

    output = Path(args.output) if args.output else source.with_name(source.stem + "_results.csv")
    results = check_links(links, out_csv=output, pause_sec=args.pause)
    counts: dict[str, int] = {}
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    print("Summary:", counts, flush=True)
    return 0


def main(argv: Optional[list[str]] = None) -> None:
    raise SystemExit(run(argv))
