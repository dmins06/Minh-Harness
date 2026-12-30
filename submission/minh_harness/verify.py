"""Post-action output and input-integrity verification via BaseEnvironment."""

from __future__ import annotations

import csv
import json
import posixpath
import re
import shlex
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import openpyxl
from harbor.environments.base import BaseEnvironment


_OUTPUT_PATH_RE = re.compile(r"(/app/output/[A-Za-z0-9._/\-]+)")


@dataclass
class VerificationReport:
    ok: bool
    checked_paths: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checked_paths": self.checked_paths,
            "issues": self.issues,
            "details": self.details,
        }


def extract_expected_output_paths(
    instruction: str, extra_paths: list[str] | None = None
) -> list[str]:
    """Find unique `/app/output/...` paths mentioned in instruction or agent report."""
    found: list[str] = []
    for raw in _OUTPUT_PATH_RE.findall(instruction):
        cleaned = raw.rstrip(".,;:)`'\"")
        if cleaned and cleaned not in found:
            found.append(cleaned)
    for raw in extra_paths or []:
        cleaned = raw.strip()
        if cleaned.startswith("/") and cleaned not in found:
            found.append(cleaned)
    return found


class OutputVerifier:
    """Verifies task outputs exist, parse cleanly, have valid content, and input files stayed intact."""

    def __init__(self, environment: BaseEnvironment) -> None:
        self.environment = environment

    async def snapshot_protected_inputs(self) -> dict[str, str]:
        """Hash existing input files under /app/files and /app/du_lieu_cu before agent edits."""
        cmd = (
            "for d in /app/files /app/du_lieu_cu; do "
            "if [ -d \"$d\" ]; then find \"$d\" -type f -exec sha256sum {} +; fi; "
            "done 2>/dev/null || true"
        )
        res = await self.environment.exec(cmd, timeout_sec=20)
        hashes: dict[str, str] = {}
        for line in (res.stdout or "").splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2:
                hashes[parts[1].strip()] = parts[0].strip()
        return hashes

    async def verify(
        self,
        instruction: str,
        reported_paths: list[str] | None = None,
        *,
        initial_input_hashes: dict[str, str] | None = None,
    ) -> VerificationReport:
        paths = extract_expected_output_paths(instruction, reported_paths)
        issues: list[str] = []
        details: dict[str, Any] = {}

        # Verify protected input directories were not unexpectedly altered
        if initial_input_hashes:
            current_hashes = await self.snapshot_protected_inputs()
            modified = [
                p
                for p, digest in initial_input_hashes.items()
                if current_hashes.get(p) != digest
            ]
            added = [p for p in current_hashes if p not in initial_input_hashes]
            if modified or added:
                details["input_changes"] = {"modified": modified, "added": added}
                issues.append(
                    f"Protected input files changed (modified={modified}, added={added}). "
                    "Restore original files unless instruction explicitly required editing them."
                )

        if not paths:
            res = await self.environment.exec(
                "find /app/output -maxdepth 3 -type f 2>/dev/null || true",
                timeout_sec=15,
            )
            paths = [
                line.strip() for line in (res.stdout or "").splitlines() if line.strip()
            ]
            if not paths:
                return VerificationReport(
                    ok=len(issues) == 0,
                    checked_paths=[],
                    issues=issues,
                    details={
                        **details,
                        "note": "No /app/output file paths detected in instruction",
                    },
                )

        for path in paths:
            stat_res = await self.environment.exec(
                f"test -f {shlex.quote(path)} && wc -c < {shlex.quote(path)}",
                timeout_sec=15,
            )
            if stat_res.return_code != 0:
                issues.append(f"Missing expected output file: {path}")
                continue
            size = int((stat_res.stdout or "0").strip() or "0")
            if size <= 0:
                issues.append(f"Output file is empty (0 bytes): {path}")
                continue

            suffix = posixpath.splitext(path)[1].lower()
            with tempfile.TemporaryDirectory(prefix="minh_verify_") as tmpdir:
                local = Path(tmpdir) / ("out" + suffix)
                await self.environment.download_file(path, local)
                if suffix == ".xlsx":
                    file_info, file_issues = self._check_xlsx(local, path)
                elif suffix == ".json":
                    file_info, file_issues = self._check_json(local, path)
                elif suffix == ".csv":
                    file_info, file_issues = self._check_csv(local, path)
                else:
                    file_info = {"size_bytes": size}
                    file_issues = []

            file_info["size_bytes"] = size
            details[path] = file_info
            issues.extend(file_issues)

        return VerificationReport(
            ok=len(issues) == 0,
            checked_paths=paths,
            issues=issues,
            details=details,
        )

    @staticmethod
    def _check_xlsx(local_path: Path, task_path: str) -> tuple[dict[str, Any], list[str]]:
        try:
            wb = openpyxl.load_workbook(local_path, data_only=False)
        except Exception as exc:
            return {}, [f"Invalid XLSX file {task_path}: {exc}"]
        try:
            sheet_stats = {}
            for name in wb.sheetnames:
                ws = wb[name]
                non_empty = sum(
                    1
                    for row in ws.iter_rows(values_only=True)
                    for val in row
                    if val is not None
                )
                sheet_stats[name] = {
                    "dimensions": ws.dimensions,
                    "non_empty_cells": non_empty,
                }
            return {"sheets": list(wb.sheetnames), "sheet_stats": sheet_stats}, []
        finally:
            wb.close()

    @staticmethod
    def _check_json(local_path: Path, task_path: str) -> tuple[dict[str, Any], list[str]]:
        try:
            parsed = json.loads(local_path.read_text(encoding="utf-8"))
        except Exception as exc:
            return {}, [f"Invalid JSON file {task_path}: {exc}"]
        info: dict[str, Any] = {"type": type(parsed).__name__}
        issues: list[str] = []
        if isinstance(parsed, dict):
            info["keys"] = list(parsed.keys())[:30]
            info["preview"] = json.dumps(parsed, ensure_ascii=False)[:400]
            if not parsed:
                issues.append(f"JSON object is empty: {task_path}")
        elif isinstance(parsed, list):
            info["length"] = len(parsed)
            info["preview"] = json.dumps(parsed[:5], ensure_ascii=False)[:400]
        return info, issues

    @staticmethod
    def _check_csv(local_path: Path, task_path: str) -> tuple[dict[str, Any], list[str]]:
        try:
            with local_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
        except Exception as exc:
            return {}, [f"Invalid CSV file {task_path}: {exc}"]
        if not rows:
            return {}, [f"CSV file has no rows: {task_path}"]
        header = rows[0]
        data_rows = rows[1:]
        issues: list[str] = []
        if not data_rows:
            issues.append(f"CSV file has header only and no data rows: {task_path}")
        expected_cols = len(header)
        bad_width = [
            i + 2 for i, row in enumerate(data_rows) if len(row) != expected_cols
        ]
        if bad_width:
            issues.append(
                f"CSV {task_path} has inconsistent column count on row(s): {bad_width[:5]}"
            )
        if expected_cols == 2 and data_rows:
            keys = [r[0].strip() for r in data_rows]
            if len(set(keys)) != len(keys):
                issues.append(f"CSV {task_path} contains duplicate keys in first column")
        return {
            "rows": len(rows),
            "data_rows": len(data_rows),
            "header": header[:20],
            "preview_rows": data_rows[:5],
        }, issues
