#!/usr/bin/env python3
"""System Health Monitoring Script (Accuknox Problem Statement 2, objective 1).

Monitors CPU, memory, disk space and running-process count on a Linux machine.
When any metric exceeds its configured threshold an ALERT is written to the
console and (optionally) a log file. Designed with no third-party dependencies
(Python standard library only) so it runs on any stock Linux host.

Usage:
    python3 system_health_monitor.py [--cpu-threshold 80] [--mem-threshold 80]
                                     [--disk-threshold 80] [--process-threshold 400]
                                     [--disk-path /] [--log-file system_health.log]
                                     [--once] [--watch N] [--interval 1] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from dataclasses import dataclass, asdict
from typing import List


DEFAULT_CPU_THRESHOLD = 80.0
DEFAULT_MEM_THRESHOLD = 80.0
DEFAULT_DISK_THRESHOLD = 80.0
DEFAULT_PROCESS_THRESHOLD = 400
DEFAULT_DISK_PATH = "/"
DEFAULT_INTERVAL = 1


@dataclass
class HealthSample:
    cpu_percent: float
    mem_percent: float
    disk_percent: float
    process_count: int
    running_count: int
    alerts: List[str]


def read_cpu_times() -> tuple[float, float]:
    """Return (total, idle) jiffies from /proc/stat aggregate 'cpu' line."""
    with open("/proc/stat", "r", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("cpu "):
                parts = line.split()
                # user nice system idle iowait irq softirq steal guest guest_nice
                values = [float(x) for x in parts[1:]]
                total = sum(values)
                idle = values[3] + (values[4] if len(values) > 4 else 0.0)
                return total, idle
    raise RuntimeError("could not read aggregate cpu line from /proc/stat")


def read_mem_percent() -> float:
    """Return memory usage percent from /proc/meminfo (MemTotal - MemAvailable)."""
    mem_total = None
    mem_available = None
    with open("/proc/meminfo", "r", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("MemTotal:"):
                mem_total = float(line.split()[1])
            elif line.startswith("MemAvailable:"):
                mem_available = float(line.split()[1])
            if mem_total is not None and mem_available is not None:
                break
    if not mem_total or mem_total <= 0:
        raise RuntimeError("could not determine memory totals from /proc/meminfo")
    used = mem_total - mem_available
    return used / mem_total * 100.0


def read_disk_percent(path: str) -> float:
    """Return disk usage percent for the filesystem holding *path*."""
    usage = shutil.disk_usage(path)
    if usage.total <= 0:
        raise RuntimeError(f"disk {path!r} reports zero total space")
    return usage.used / usage.total * 100.0


def read_process_counts() -> tuple[int, int]:
    """Return (total_process_count, running_process_count)."""
    total = 0
    running = 0
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        total += 1
        stat_path = f"/proc/{entry}/stat"
        try:
            with open(stat_path, "r", encoding="utf-8", errors="replace") as fh:
                contents = fh.read()
            # state is the field inside the last pair of parentheses (comm may
            # itself contain spaces), followed by the remaining fields.
            state = ""
            if "(" in contents and ")" in contents:
                after = contents.rsplit(")", 1)[1].strip().split()
                if after:
                    state = after[0]  # state char comes right after comm )
            if state == "R":
                running += 1
        except (OSError, ValueError):
            # Process may have disappeared between listdir and open.
            continue
    return total, running


def sample_once(interval: float = DEFAULT_INTERVAL) -> HealthSample:
    """Take one health sample, measuring CPU over *interval* seconds."""
    total1, idle1 = read_cpu_times()
    time.sleep(max(0.0, interval))
    total2, idle2 = read_cpu_times()

    total_delta = total2 - total1
    idle_delta = idle2 - idle1
    cpu_percent = 0.0 if total_delta <= 0 else (1.0 - idle_delta / total_delta) * 100.0
    cpu_percent = max(0.0, min(100.0, cpu_percent))

    mem_percent = read_mem_percent()
    disk_percent = read_disk_percent(DEFAULT_DISK_PATH)
    process_count, running_count = read_process_counts()

    alerts: List[str] = []
    if cpu_percent > DEFAULT_CPU_THRESHOLD:
        alerts.append(f"CPU usage {cpu_percent:.1f}% > {DEFAULT_CPU_THRESHOLD:.0f}%")
    if mem_percent > DEFAULT_MEM_THRESHOLD:
        alerts.append(f"memory usage {mem_percent:.1f}% > {DEFAULT_MEM_THRESHOLD:.0f}%")
    if disk_percent > DEFAULT_DISK_THRESHOLD:
        alerts.append(f"disk usage on {DEFAULT_DISK_PATH} {disk_percent:.1f}% > {DEFAULT_DISK_THRESHOLD:.0f}%")
    if process_count > DEFAULT_PROCESS_THRESHOLD:
        alerts.append(
            f"process count {process_count} > threshold {DEFAULT_PROCESS_THRESHOLD}"
        )

    return HealthSample(
        cpu_percent=cpu_percent,
        mem_percent=mem_percent,
        disk_percent=disk_percent,
        process_count=process_count,
        running_count=running_count,
        alerts=alerts,
    )


def format_sample(sample: HealthSample, json_output: bool = False) -> str:
    if json_output:
        return json.dumps(asdict(sample), sort_keys=True)
    status = "ALERT" if sample.alerts else "OK"
    alert_text = "; ".join(sample.alerts) if sample.alerts else "all metrics within thresholds"
    return (
        f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {status}: "
        f"cpu={sample.cpu_percent:.1f}% mem={sample.mem_percent:.1f}% "
        f"disk={sample.disk_percent:.1f}% procs={sample.process_count} "
        f"(running={sample.running_count}) | {alert_text}"
    )


def append_log(log_file: str | None, message: str) -> None:
    if not log_file:
        return
    with open(log_file, "a", encoding="utf-8") as fh:
        fh.write(message + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Monitor Linux system health and alert on threshold breaches."
    )
    parser.add_argument("--cpu-threshold", type=float, default=DEFAULT_CPU_THRESHOLD,
                        help="CPU usage alert threshold in percent (default: %(default)s)")
    parser.add_argument("--mem-threshold", type=float, default=DEFAULT_MEM_THRESHOLD,
                        help="Memory usage alert threshold in percent (default: %(default)s)")
    parser.add_argument("--disk-threshold", type=float, default=DEFAULT_DISK_THRESHOLD,
                        help="Disk usage alert threshold in percent (default: %(default)s)")
    parser.add_argument("--process-threshold", type=int, default=DEFAULT_PROCESS_THRESHOLD,
                        help="Running process count alert threshold (default: %(default)s)")
    parser.add_argument("--disk-path", default=DEFAULT_DISK_PATH,
                        help="Filesystem path to check disk usage for (default: %(default)s)")
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL,
                        help="Seconds to measure CPU over (default: %(default)s)")
    parser.add_argument("--once", action="store_true",
                        help="Take a single sample and exit (default behaviour)")
    parser.add_argument("--watch", type=int, metavar="N",
                        help="Repeat sampling N times, one per --interval seconds")
    parser.add_argument("--log-file", default=None,
                        help="Append every sample line to this log file")
    parser.add_argument("--json", action="store_true",
                        help="Emit machine-readable JSON lines")
    return parser


def main(argv: List[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    # Bind thresholds onto module-level defaults used by sampling helpers.
    globals()["DEFAULT_CPU_THRESHOLD"] = args.cpu_threshold
    globals()["DEFAULT_MEM_THRESHOLD"] = args.mem_threshold
    globals()["DEFAULT_DISK_THRESHOLD"] = args.disk_threshold
    globals()["DEFAULT_PROCESS_THRESHOLD"] = args.process_threshold

    count = args.watch if args.watch is not None else 1
    any_alert = False

    for i in range(count):
        sample = sample_once(interval=args.interval)
        sample.disk_percent = read_disk_percent(args.disk_path)
        # Recompute disk alert with the requested path after defaults rebound.
        if sample.disk_percent > args.disk_threshold:
            sample.alerts.append(
                f"disk usage on {args.disk_path} {sample.disk_percent:.1f}% > {args.disk_threshold:.0f}%"
            )
        line = format_sample(sample, json_output=args.json)
        print(line)
        append_log(args.log_file, line)
        if sample.alerts:
            any_alert = True
        if i < count - 1:
            time.sleep(max(0.0, args.interval))

    return 1 if any_alert else 0


if __name__ == "__main__":
    sys.exit(main())
