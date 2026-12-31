#!/usr/bin/env python3
"""Application Health Checker (Accuknox Problem Statement 2, objective 4).

Checks the uptime of one or more HTTP(S) endpoints and classifies each as UP or
DOWN based on the HTTP status code. Uses only the Python standard library
(urllib), so no network service beyond Python itself is required.

A URL is UP when its status falls within --expected-status (default 200-399).
It is DOWN on unexpected status codes, timeouts, DNS/connection failures, or
TLS errors. Optional retries soften transient failures.

Usage:
    python3 app_health_checker.py --url https://example.com \
        [--url https://example.com/health] --timeout 5 --retries 2 \
        --expected-status 200-299 --ca-cert /path/to/ca.crt [--json]
"""

from __future__ import annotations

import argparse
import json
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from typing import List, Optional, Tuple


def parse_expected_status(spec: str) -> List[Tuple[int, int]]:
    """Parse a spec like '200-299,301,404' into a list of (lo, hi) ranges."""
    ranges: List[Tuple[int, int]] = []
    for token in spec.split(","):
        token = token.strip()
        if not token:
            continue
        if "-" in token:
            lo_s, hi_s = token.split("-", 1)
            lo, hi = int(lo_s), int(hi_s)
        else:
            lo = hi = int(token)
        if lo < 100 or hi > 599 or lo > hi:
            raise ValueError(f"invalid status range: {token}")
        ranges.append((lo, hi))
    return ranges or [(200, 399)]


def status_in_ranges(status: int, ranges: List[Tuple[int, int]]) -> bool:
    return any(lo <= status <= hi for lo, hi in ranges)


class CheckResult:
    def __init__(self, url: str):
        self.url = url
        self.status: Optional[int] = None
        self.latency_ms: Optional[float] = None
        self.error: Optional[str] = None
        self.up: bool = False
        self.attempts: int = 0


def check_one(url: str, timeout: float, expected: List[Tuple[int, int]],
              retries: int, ca_cert: Optional[str], insecure: bool) -> CheckResult:
    result = CheckResult(url)
    ctx: Optional[ssl.SSLContext] = None
    if url.lower().startswith("https:"):
        ctx = ssl.create_default_context()
        if insecure:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        elif ca_cert:
            ctx.load_verify_locations(cafile=ca_cert)

    last_error: Optional[str] = None
    for attempt in range(1, retries + 1):
        result.attempts = attempt
        start = time.monotonic()
        try:
            req = urllib.request.Request(url, method="GET", headers={"User-Agent": "wisecow-health-checker/1.0"})
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                result.status = resp.status
                resp.read(1)  # force the handshake/headers to complete
            result.latency_ms = round((time.monotonic() - start) * 1000, 2)
            result.up = status_in_ranges(result.status, expected)
            if result.up:
                return result
            last_error = f"unexpected status {result.status}"
        except urllib.error.HTTPError as exc:
            result.status = exc.code
            result.latency_ms = round((time.monotonic() - start) * 1000, 2)
            last_error = f"HTTP {exc.code}"
            if status_in_ranges(exc.code, expected):
                result.up = True
                return result
        except urllib.error.URLError as exc:
            reason = str(exc.reason)
            if isinstance(exc.reason, ssl.SSLCertVerificationError):
                reason = f"TLS certificate verification failed: {exc.reason.verify_message}"
            elif isinstance(exc.reason, socket.timeout):
                reason = "connection timed out"
            last_error = reason
        except socket.timeout:
            last_error = "connection timed out"
        except Exception as exc:  # noqa: BLE001 - surface any transport error as DOWN
            last_error = f"{type(exc).__name__}: {exc}"

    result.error = last_error or "unknown error"
    result.up = False
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Check HTTP(S) application uptime and report UP/DOWN.")
    parser.add_argument("--url", action="append", required=True,
                        help="URL to check (repeatable)")
    parser.add_argument("--timeout", type=float, default=5.0,
                        help="Per-request timeout in seconds (default: %(default)s)")
    parser.add_argument("--retries", type=int, default=1,
                        help="Retries before declaring DOWN (default: %(default)s)")
    parser.add_argument("--expected-status", default="200-399",
                        help="Comma-separated status ranges considered UP (default: 200-399)")
    parser.add_argument("--ca-cert", default=None,
                        help="Path to a CA bundle for trusting private/self-signed TLS (HTTPS only)")
    parser.add_argument("--insecure", action="store_true",
                        help="Skip TLS certificate verification (insecure, opt-in)")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    parser.add_argument("--out", default=None, help="Write report to this file as well")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    expected = parse_expected_status(args.expected_status)

    results = [check_one(u, args.timeout, expected, max(1, args.retries),
                         args.ca_cert, args.insecure) for u in args.url]

    all_up = all(r.up for r in results)

    if args.json:
        report = {
            "all_up": all_up,
            "checked_at": __import__("datetime").datetime.utcnow().isoformat() + "Z",
            "results": [
                {
                    "url": r.url,
                    "up": r.up,
                    "status": r.status,
                    "latency_ms": r.latency_ms,
                    "error": r.error,
                    "attempts": r.attempts,
                }
                for r in results
            ],
        }
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("=== Application Health Check ===")
        for r in results:
            state = "UP" if r.up else "DOWN"
            detail = ""
            if r.status is not None:
                detail += f"status={r.status}"
            if r.latency_ms is not None:
                detail += f" latency={r.latency_ms}ms"
            if r.attempts > 1:
                detail += f" attempts={r.attempts}"
            if r.error:
                detail += f" error={r.error}"
            print(f"[{state}] {r.url} {detail}".strip())
        print()
        print(f"Summary: {sum(1 for r in results if r.up)}/{len(results)} UP")

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write((json.dumps if args.json else str)(
                {"all_up": all_up, "results": [
                    {"url": r.url, "up": r.up, "status": r.status,
                     "latency_ms": r.latency_ms, "error": r.error, "attempts": r.attempts}
                    for r in results]
                }, indent=2, sort_keys=True) if args.json else "\n".join(
                    f"[{'UP' if r.up else 'DOWN'}] {r.url}" for r in results))
            fh.write("\n")

    return 0 if all_up else 1


if __name__ == "__main__":
    sys.exit(main())
