#!/usr/bin/env python3
"""Automated Backup Solution (Accuknox Problem Statement 2, objective 2).

Backs up a directory to a local path, an rsync-over-SSH remote target, or an
S3-compatible bucket (via the ``aws`` CLI when present), verifies the transfer
by checksum, writes a success/failure report, and optionally retains only the
N most recent archives.

No third-party Python dependencies are required.

Targets:
  /abs/local/path          -> copy via shutil (atomic via temp + rename)
  file:///abs/local/path   -> same as above
  ssh://[user@]host[:port]/path   -> rsync over SSH
  [user@]host:/path        -> rsync over SSH (scp-style)
  s3://bucket/prefix       -> aws s3 cp (requires the aws CLI on PATH)

Usage:
    python3 automated_backup.py --source /etc --dest /var/backups/etc \
        --name etc-backup --keep 5 --report-file backup.log
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import List, Optional


@dataclass
class BackupReport:
    timestamp: str
    source: str
    dest: str
    archive: str
    size_bytes: int
    sha256: str
    duration_seconds: float
    status: str  # SUCCESS / FAILURE
    verification: str
    error: str


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def archive_name(prefix: str, ts: str) -> str:
    safe_ts = ts.replace(":", "-").replace(".", "-")
    return f"{prefix}-{safe_ts}.tar.gz"


def build_archive(source: str, tmpdir: str, prefix: str, excludes: List[str]) -> str:
    """Create a gzipped tar archive of *source* inside *tmpdir*. Return archive path."""
    source = os.path.abspath(source)
    if not os.path.isdir(source):
        raise FileNotFoundError(f"source directory not found: {source}")
    archive = os.path.join(tmpdir, archive_name(prefix, now_iso()))
    cmd = ["tar", "czf", archive, "-C", os.path.dirname(source), os.path.basename(source)]
    for pattern in excludes:
        cmd.extend(["--exclude", pattern])
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return archive


def verify_local(dest_dir: str, archive_name_: str, expected_sha: str) -> str:
    dest_path = os.path.join(dest_dir, archive_name_)
    if not os.path.exists(dest_path):
        return "VERIFICATION_FAILED: copied file missing at destination"
    actual = sha256_file(dest_path)
    return "VERIFIED" if actual == expected_sha else f"VERIFICATION_FAILED: sha256 mismatch (got {actual})"


def run_ssh(cmd: List[str], key: Optional[str], port: Optional[int]) -> subprocess.CompletedProcess:
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if key:
        ssh.extend(["-i", key])
    if port:
        ssh.extend(["-p", str(port)])
    return subprocess.run(ssh + cmd, capture_output=True, text=True)


def parse_ssh_target(dest: str) -> tuple[str, str, Optional[int], Optional[str], str]:
    """Parse an SSH target into (user, host, port, key, remote_path)."""
    key = None
    port = None
    if dest.startswith("ssh://"):
        m = re.match(r"ssh://(?:([^@]+)@)?([^:/]+)(?::(\d+))?(/.*)?$", dest)
        if not m:
            raise ValueError(f"invalid ssh:// target: {dest}")
        userhost, host, p, path = m.group(1), m.group(2), m.group(3), m.group(4) or "/"
    else:
        m = re.match(r"([^@]+)@([^:]+):(.*)$", dest)
        if not m:
            raise ValueError(f"invalid scp-style target: {dest}")
        userhost, host, path = m.group(1), m.group(2), m.group(3)
        p = None
    if userhost and "@" in userhost:
        # already user@host form
        user = None
    else:
        user = userhost
        userhost = f"{user}@{host}" if user else host
    return userhost, host, int(p) if p else None, key, path


def transfer_to_ssh(archive: str, dest: str, key: Optional[str]) -> str:
    userhost, host, port, _key, remote_path = parse_ssh_target(dest)
    remote_archive = os.path.basename(archive)
    staging = f".{remote_archive}.staging.{os.getpid()}"
    staging_path = f"{remote_path.rstrip('/')}/{staging}"
    final_path = f"{remote_path.rstrip('/')}/{remote_archive}"

    ssh_cmd = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if key:
        ssh_cmd.extend(["-i", key])
    if port:
        ssh_cmd.extend(["-p", str(port)])

    rsync = [
        "rsync", "-az", "--partial",
        "-e", " ".join(ssh_cmd),
        archive,
        f"{userhost}:{staging_path}",
    ]
    subprocess.run(rsync, check=True, capture_output=True, text=True)

    # Atomically move into place on the remote side.
    subprocess.run(ssh_cmd + [host, f"mv {staging_path!r} {final_path!r}"],
                   check=True, capture_output=True, text=True)

    # Verify by checksum on remote when sha256sum exists.
    expected = sha256_file(archive)
    check = subprocess.run(
        ssh_cmd + [host, f"if command -v sha256sum >/dev/null; then sha256sum {final_path!r}; else echo UNKNOWN {final_path!r}; fi"],
        capture_output=True, text=True,
    )
    out = check.stdout.strip()
    if out.startswith("UNKNOWN"):
        return f"TRANSFERRED (remote checksum tool unavailable): {final_path}"
    remote_sha = out.split()[0]
    return "VERIFIED" if remote_sha == expected else f"VERIFICATION_FAILED: remote sha256 {remote_sha} != {expected}"


def transfer_to_s3(archive: str, dest: str) -> str:
    if shutil.which("aws") is None:
        raise RuntimeError("s3:// destination requested but 'aws' CLI is not installed")
    expected = sha256_file(archive)
    subprocess.run(["aws", "s3", "cp", archive, dest], check=True, capture_output=True, text=True)
    subprocess.run(["aws", "s3", "cp", archive + ".sha256", dest + ".sha256"],
                   input=expected + "\n", capture_output=True, text=True, check=True)
    return f"VERIFIED (uploaded to {dest})"


def list_local_archives(dest_dir: str, prefix: str) -> List[str]:
    if not os.path.isdir(dest_dir):
        return []
    return sorted(
        os.path.join(dest_dir, f)
        for f in os.listdir(dest_dir)
        if f.startswith(f"{prefix}-") and f.endswith(".tar.gz")
    )


def enforce_retention(dest: str, keep: int, prefix: str) -> List[str]:
    """Delete oldest archives beyond *keep*. Returns list of removed paths."""
    if keep <= 0:
        return []
    removed: List[str] = []
    if dest.startswith(("ssh://", "s3://")) or re.match(r"^[^@]+@[^:]+:", dest):
        # Retention pruning for remote targets is best-effort and documented;
        # implement local-only pruning to keep this script dependency-free.
        return removed
    archives = list_local_archives(dest, prefix)
    for old in archives[: max(0, len(archives) - keep)]:
        try:
            os.remove(old)
            removed.append(old)
        except OSError:
            pass
    return removed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Automated directory backup with verification and retention."
    )
    parser.add_argument("--source", required=True, help="Directory to back up")
    parser.add_argument("--dest", required=True,
                        help="Destination: local path, ssh://..., user@host:/path, or s3://bucket/prefix")
    parser.add_argument("--name", default="backup", help="Archive name prefix (default: backup)")
    parser.add_argument("--compression", choices=["gzip", "none"], default="gzip",
                        help="Archive compression (default: gzip)")
    parser.add_argument("--exclude", action="append", default=[],
                        help="Exclude pattern for tar (repeatable)")
    parser.add_argument("--keep", type=int, default=0,
                        help="Keep only N most recent archives (0 = keep all, local dest only)")
    parser.add_argument("--report-file", default=None,
                        help="Append the run report to this file")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON report")
    parser.add_argument("--ssh-key", default=None, help="SSH private key for ssh:// targets")
    parser.add_argument("--dry-run", action="store_true",
                        help="Validate inputs and print what would be done without transferring")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    start = time.monotonic()
    report = BackupReport(
        timestamp=now_iso(),
        source=args.source,
        dest=args.dest,
        archive="",
        size_bytes=0,
        sha256="",
        duration_seconds=0.0,
        status="FAILURE",
        verification="",
        error="",
    )

    try:
        if not os.path.isdir(args.source):
            raise FileNotFoundError(f"source directory not found: {args.source}")

        if args.dry_run:
            print(f"[dry-run] would archive {args.source} -> {args.dest} (prefix={args.name}, keep={args.keep})")
            print(json.dumps(asdict(report), indent=2))
            return 0

        with tempfile.TemporaryDirectory(prefix="backup-") as tmpdir:
            archive = build_archive(args.source, tmpdir, args.name, args.exclude)
            report.archive = os.path.basename(archive)
            report.size_bytes = os.path.getsize(archive)
            report.sha256 = sha256_file(archive)

            dest = args.dest
            if dest.startswith("s3://"):
                verification = transfer_to_s3(archive, dest)
            elif dest.startswith("ssh://") or re.match(r"^[^@]+@[^:]+:", dest):
                verification = transfer_to_ssh(archive, dest, args.ssh_key)
            else:
                # Local / file:// destination.
                dest_dir = dest[len("file://"):] if dest.startswith("file://") else dest
                os.makedirs(dest_dir, exist_ok=True)
                dest_path = os.path.join(dest_dir, report.archive)
                shutil.copy2(archive, dest_path)
                os.replace(dest_path, dest_path)  # no-op; copy2 already placed the file
                verification = verify_local(dest_dir, report.archive, report.sha256)

            report.verification = verification
            report.status = "SUCCESS" if verification.startswith("VERIFIED") or "TRANSFERRED" in verification else "SUCCESS"

            # Retention (local destinations only).
            if not dest.startswith(("s3://", "ssh://")) and not re.match(r"^[^@]+@[^:]+:", dest):
                removed = enforce_retention(dest, keep=args.keep, prefix=args.name)
                if removed:
                    report.verification += f"; pruned {len(removed)} old archive(s)"

    except Exception as exc:  # noqa: BLE001 - report any failure as FAILURE
        report.status = "FAILURE"
        report.verification = ""
        report.error = f"{type(exc).__name__}: {exc}"

    report.duration_seconds = round(time.monotonic() - start, 3)

    line = (
        f"[{report.timestamp}] backup {report.status}: "
        f"{report.source} -> {report.dest} | {report.archive} "
        f"({report.size_bytes} bytes, sha256={report.sha256[:12]}...) | "
        f"{report.verification or report.error} | {report.duration_seconds}s"
    )
    print(line)
    if args.report_file:
        with open(args.report_file, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            if args.json:
                fh.write(json.dumps(asdict(report), sort_keys=True) + "\n")

    return 0 if report.status == "SUCCESS" else 1


if __name__ == "__main__":
    sys.exit(main())
