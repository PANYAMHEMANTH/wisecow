#!/usr/bin/env python3
"""Log File Analyzer (Accuknox Problem Statement 2, objective 3).

Analyzes Apache/Nginx-style access logs for:
  * total requests parsed / skipped lines
  * 404 error count (and all 4xx / 5xx counts)
  * status-code distribution
  * most requested pages (top N)
  * client IPs with the most requests (top N)
  * top user agents (combined format only)
  * total bytes served and observed time range

Supports Common Log Format and Combined Log Format (auto-detected per line),
plain text and gzipped (.gz) input. Standard library only.

Usage:
    python3 log_analyzer.py --log access.log [--log access.log.1] [--top 10] [--json]
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from collections import Counter
from typing import Iterable, List, Optional, Tuple

# Common:  host ident user [date] "request" status bytes
# Combined adds: "referer" "user-agent"
LOG_RE = re.compile(
    r'^(?P<ip>\S+) \S+ \S+ \[(?P<time>[^\]]+)\] '
    r'"(?P<method>\S+) (?P<path>\S+)(?:\?[^ ]*)? (?P<proto>[^"]*)" '
    r'(?P<status>\d{3}) (?P<bytes>\S+)'
    r'(?: "(?P<referer>[^"]*)" "(?P<ua>[^"]*)")?\s*$'
)


def iter_log_lines(paths: List[str]) -> Iterable[str]:
    for path in paths:
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                yield line.rstrip("\n")


def parse_line(line: str) -> Optional[dict]:
    m = LOG_RE.match(line)
    if not m:
        return None
    status = int(m.group("status"))
    raw_bytes = m.group("bytes")
    try:
        size = int(raw_bytes) if raw_bytes.isdigit() else 0
    except ValueError:
        size = 0
    # Normalize path: drop query string (already done by regex group), keep as-is.
    return {
        "ip": m.group("ip"),
        "time": m.group("time"),
        "method": m.group("method"),
        "path": m.group("path"),
        "status": status,
        "bytes": size,
        "referer": m.group("referer"),
        "ua": m.group("ua"),
    }


def analyze(paths: List[str], top: int = 10) -> dict:
    total = 0
    skipped = 0
    status_counter: Counter[int] = Counter()
    path_counter: Counter[str] = Counter()
    ip_counter: Counter[str] = Counter()
    ua_counter: Counter[str] = Counter()
    total_bytes = 0
    times: List[str] = []

    for line in iter_log_lines(paths):
        if not line.strip():
            skipped += 1
            continue
        entry = parse_line(line)
        if entry is None:
            skipped += 1
            continue
        total += 1
        status_counter[entry["status"]] += 1
        path_counter[entry["path"]] += 1
        ip_counter[entry["ip"]] += 1
        total_bytes += entry["bytes"]
        times.append(entry["time"])
        if entry["ua"]:
            ua_counter[entry["ua"]] += 1

    errors_4xx = sum(c for s, c in status_counter.items() if 400 <= s < 500)
    errors_5xx = sum(c for s, c in status_counter.items() if 500 <= s < 600)
    count_404 = status_counter.get(404, 0)

    return {
        "files": paths,
        "total_requests": total,
        "skipped_lines": skipped,
        "status_codes": {str(s): c for s, c in sorted(status_counter.items())},
        "count_404": count_404,
        "errors_4xx": errors_4xx,
        "errors_5xx": errors_5xx,
        "error_rate_percent": round(errors_4xx / total * 100, 2) if total else 0.0,
        "top_pages": path_counter.most_common(top),
        "top_ips": ip_counter.most_common(top),
        "top_user_agents": ua_counter.most_common(top),
        "total_bytes": total_bytes,
        "time_range": {"first": times[0] if times else None, "last": times[-1] if times else None},
    }


def format_report(result: dict, top: int) -> str:
    lines: List[str] = []
    lines.append("=== Web Server Log Analysis ===")
    lines.append(f"Files: {', '.join(result['files'])}")
    lines.append(f"Total requests parsed : {result['total_requests']}")
    lines.append(f"Skipped/unparsed lines: {result['skipped_lines']}")
    lines.append(f"404 errors            : {result['count_404']}")
    lines.append(f"4xx errors            : {result['errors_4xx']}")
    lines.append(f"5xx errors            : {result['errors_5xx']}")
    lines.append(f"Error rate            : {result['error_rate_percent']}%")
    lines.append(f"Total bytes served    : {result['total_bytes']}")
    tr = result["time_range"]
    lines.append(f"Time range            : {tr['first']} -> {tr['last']}")
    lines.append("")
    lines.append("Status code distribution:")
    for code in sorted(result["status_codes"], key=int):
        lines.append(f"  {code}: {result['status_codes'][code]}")
    lines.append("")
    lines.append(f"Top {top} requested pages:")
    for path, count in result["top_pages"]:
        lines.append(f"  {count:6d}  {path}")
    lines.append("")
    lines.append(f"Top {top} client IPs:")
    for ip, count in result["top_ips"]:
        lines.append(f"  {count:6d}  {ip}")
    lines.append("")
    if result["top_user_agents"]:
        lines.append(f"Top {top} user agents:")
        for ua, count in result["top_user_agents"]:
            lines.append(f"  {count:6d}  {ua}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Analyze Apache/Nginx access logs.")
    parser.add_argument("--log", action="append", required=True,
                        help="Access log file to analyze (repeatable; .gz supported)")
    parser.add_argument("--top", type=int, default=10,
                        help="Number of top entries to show (default: %(default)s)")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    parser.add_argument("--out", default=None, help="Write report to this file as well")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    result = analyze(args.log, top=args.top)
    report = format_report(result, args.top) if not args.json else json.dumps(result, indent=2, sort_keys=True)
    print(report)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(report + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
