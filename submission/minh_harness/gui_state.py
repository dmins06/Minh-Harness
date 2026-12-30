"""Three-domain GUI state & structural verification (policy, list survey, record processing).

Separates GUI task progress into three strictly independent domains:
1. `policy`: screenshot-grounded document reading (start/end observed, sections
   bound to observed screen_hash, numbering gaps, cross-references, missing
   document parts). Never invalidated by unviewed list pages.
2. `list_survey`: pages viewed, unviewed pages, in-scope records, out-of-scope
   records.
3. `record_processing`: per-record evidence verification, decision, and
   post-save screenshot confirmation (`saved_confirmed` requires an observed
   `saved_screen_hash` and `evidence_checked` with an observed `evidence_screen_hash`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


_HEADING_NUM_RE = re.compile(
    r"(?i)(?:điều|mục|phần|chương|section|article|clause|rule)\s*(\d+)|\b(\d+)\s*[.)]"
)
_CROSS_REF_RE = re.compile(
    r"(?i)\b(điều|mục|phần|chương|section|article|clause)\s+(\d+)\b"
)


@dataclass
class CompletenessResult:
    complete: bool
    issues: list[str] = field(default_factory=list)
    observed_section_numbers: list[int] = field(default_factory=list)
    missing_section_numbers: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "complete": self.complete,
            "issues": self.issues,
            "observed_section_numbers": self.observed_section_numbers,
            "missing_section_numbers": self.missing_section_numbers,
        }


@dataclass
class TaskGuiReadiness:
    ready_to_finish: bool
    policy_complete: bool
    list_survey_complete: bool
    all_records_confirmed: bool
    issues: list[str] = field(default_factory=list)
    confirmed_records: list[str] = field(default_factory=list)
    unconfirmed_records: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ready_to_finish": self.ready_to_finish,
            "policy_complete": self.policy_complete,
            "list_survey_complete": self.list_survey_complete,
            "all_records_confirmed": self.all_records_confirmed,
            "issues": self.issues,
            "confirmed_records": self.confirmed_records,
            "unconfirmed_records": self.unconfirmed_records,
        }


def _extract_heading_number(heading: str) -> int | None:
    m = _HEADING_NUM_RE.search(heading.strip())
    if not m:
        return None
    raw = m.group(1) or m.group(2)
    return int(raw) if raw and raw.isdigit() else None


def _get_policy_dict(gui_progress: dict[str, Any]) -> dict[str, Any]:
    """Read `policy` domain with backward-compatible fallback to flat fields."""
    if isinstance(gui_progress.get("policy"), dict):
        return gui_progress["policy"]
    return {
        "start_of_document": gui_progress.get("start_of_document"),
        "end_of_document": gui_progress.get("end_of_document"),
        "sections": gui_progress.get("policy_sections"),
        "notes": gui_progress.get("policy_notes"),
        "missing_document_parts": gui_progress.get("missing_document_parts") or [],
        "read_complete": gui_progress.get("policy_read"),
    }


def evaluate_document_completeness(
    gui_progress: dict[str, Any],
    observed_hashes: set[str],
) -> CompletenessResult:
    """Evaluate ONLY the `policy` domain for screenshot-grounded reading completeness.

    Unviewed list pages (`list_survey.unviewed_pages`) NEVER invalidate policy completeness.
    """
    policy = _get_policy_dict(gui_progress)
    issues: list[str] = []

    if policy.get("start_of_document") is not True:
        issues.append(
            "Start/top of document has not been observed (`start_of_document` is not true)."
        )
    if policy.get("end_of_document") is not True:
        issues.append(
            "End/bottom of document has not been observed (`end_of_document` is not true)."
        )

    sections = policy.get("sections")
    if not isinstance(sections, list) or not sections:
        issues.append(
            "No screenshot-grounded policy sections recorded; bind each observed "
            "heading/clause to its `screen_hash`."
        )
        return CompletenessResult(complete=False, issues=issues)

    observed_nums: set[int] = set()
    referenced_nums: set[int] = set()
    valid_section_count = 0

    for idx, sec in enumerate(sections):
        if not isinstance(sec, dict):
            issues.append(f"policy.sections[{idx}] must be an object.")
            continue
        sh = str(sec.get("screen_hash") or "").strip()
        heading = str(sec.get("heading") or "").strip()
        summary = str(sec.get("summary") or "").strip()
        if not sh or sh not in observed_hashes:
            issues.append(
                f"policy.sections[{idx}] ({heading or 'unnamed'}) cites unobserved screen_hash {sh!r}."
            )
            continue
        if not heading and not summary:
            issues.append(f"policy.sections[{idx}] has empty heading and summary.")
            continue
        valid_section_count += 1
        num = _extract_heading_number(heading)
        if num is not None and 1 <= num <= 50:
            observed_nums.add(num)
        for _, ref_num in _CROSS_REF_RE.findall(summary):
            n = int(ref_num)
            if 1 <= n <= 50:
                referenced_nums.add(n)

    notes = str(policy.get("notes") or "")
    for _, ref_num in _CROSS_REF_RE.findall(notes):
        n = int(ref_num)
        if 1 <= n <= 50:
            referenced_nums.add(n)

    if valid_section_count == 0:
        issues.append("No valid screenshot-grounded policy sections found.")

    missing_nums: set[int] = set()
    if observed_nums:
        max_num = max(observed_nums)
        for expected in range(1, max_num + 1):
            if expected not in observed_nums:
                missing_nums.add(expected)
    for ref in referenced_nums:
        if observed_nums and ref not in observed_nums:
            missing_nums.add(ref)

    if missing_nums:
        issues.append(
            f"Missing or referenced numbered section(s) not yet observed: {sorted(missing_nums)} "
            f"(observed: {sorted(observed_nums)})."
        )

    missing_doc = policy.get("missing_document_parts")
    if isinstance(missing_doc, list) and any(str(x).strip() for x in missing_doc):
        issues.append(f"Missing document parts remain: {missing_doc}")

    return CompletenessResult(
        complete=len(issues) == 0,
        issues=issues,
        observed_section_numbers=sorted(observed_nums),
        missing_section_numbers=sorted(missing_nums),
    )


def evaluate_task_gui_readiness(
    gui_progress: dict[str, Any],
    observed_hashes: set[str],
    *,
    require_policy: bool = True,
) -> TaskGuiReadiness:
    """Evaluate all 3 domains independently for task-level finish gating."""
    issues: list[str] = []

    # 1. Policy domain
    policy_res = evaluate_document_completeness(gui_progress, observed_hashes)
    policy_complete = policy_res.complete
    if require_policy and not policy_complete:
        issues.extend([f"[policy] {i}" for i in policy_res.issues])

    # 2. List survey domain
    survey = gui_progress.get("list_survey") if isinstance(gui_progress.get("list_survey"), dict) else {}
    unviewed_pages = [
        str(p).strip() for p in (survey.get("unviewed_pages") or []) if str(p).strip()
    ]
    in_scope = [
        str(r).strip() for r in (survey.get("in_scope_records") or []) if str(r).strip()
    ]
    list_survey_complete = len(unviewed_pages) == 0
    if unviewed_pages:
        issues.append(f"[list_survey] Unviewed list pages remain: {unviewed_pages}")

    # 3. Record processing domain
    proc = (
        gui_progress.get("record_processing")
        if isinstance(gui_progress.get("record_processing"), dict)
        else {}
    )
    records_map = proc.get("records") if isinstance(proc.get("records"), dict) else {}
    confirmed: list[str] = []
    unconfirmed: list[str] = []

    for rec_id, rec in records_map.items():
        if not isinstance(rec, dict):
            unconfirmed.append(str(rec_id))
            continue
        ev_ok = (
            rec.get("evidence_checked") is True
            and str(rec.get("evidence_screen_hash") or "").strip() in observed_hashes
        )
        save_ok = (
            rec.get("saved_confirmed") is True
            and str(rec.get("saved_screen_hash") or "").strip() in observed_hashes
        )
        if require_policy and not policy_complete:
            unconfirmed.append(str(rec_id))
            issues.append(
                f"[record_processing] Record {rec_id} cannot be confirmed while policy is incomplete."
            )
        elif ev_ok and save_ok:
            confirmed.append(str(rec_id))
        else:
            unconfirmed.append(str(rec_id))
            missing_bits = []
            if not ev_ok:
                missing_bits.append("observed evidence_screen_hash")
            if not save_ok:
                missing_bits.append("post-save observed saved_screen_hash")
            issues.append(
                f"[record_processing] Record {rec_id} lacks {', '.join(missing_bits)}."
            )

    for rec_id in in_scope:
        if rec_id not in confirmed and rec_id not in unconfirmed:
            unconfirmed.append(rec_id)
            issues.append(f"[record_processing] In-scope record {rec_id} has not been processed.")

    all_records_confirmed = len(unconfirmed) == 0 and (
        len(in_scope) == 0 or all(r in confirmed for r in in_scope)
    )
    ready = (not require_policy or policy_complete) and list_survey_complete and all_records_confirmed
    return TaskGuiReadiness(
        ready_to_finish=ready,
        policy_complete=policy_complete,
        list_survey_complete=list_survey_complete,
        all_records_confirmed=all_records_confirmed,
        issues=issues,
        confirmed_records=sorted(set(confirmed)),
        unconfirmed_records=sorted(set(unconfirmed)),
    )


def _merge_sections(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
    default_hash: str,
) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    for sec in existing:
        if isinstance(sec, dict):
            key = str(sec.get("heading") or "").strip().lower() or str(len(by_key))
            by_key[key] = dict(sec)
    for sec in incoming:
        if isinstance(sec, dict):
            sec_copy = dict(sec)
            if not sec_copy.get("screen_hash"):
                sec_copy["screen_hash"] = default_hash
            key = str(sec_copy.get("heading") or "").strip().lower() or str(len(by_key))
            by_key[key] = sec_copy
    return list(by_key.values())


def merge_gui_progress(
    current: dict[str, Any],
    supplied: dict[str, Any],
    *,
    last_screen_hash: str | None,
    observed_hashes: set[str],
) -> tuple[bool, CompletenessResult | None, str | None]:
    """Validate and merge an agent-supplied `gui_progress` update into the 3-domain state."""
    if not isinstance(supplied, dict):
        return False, None, "gui_progress must be an object"
    if not last_screen_hash or supplied.get("evidence_screen_hash") != last_screen_hash:
        return (
            False,
            None,
            f"evidence_screen_hash must match the latest observed screenshot ({last_screen_hash!r})",
        )

    # Initialize 3 independent domains
    policy = dict(current.get("policy") or {})
    list_survey = dict(current.get("list_survey") or {})
    record_processing = dict(current.get("record_processing") or {})
    records_map = dict(record_processing.get("records") or {})

    # 1. Merge `policy` domain (supports both nested `policy` and legacy flat keys)
    in_policy = supplied.get("policy") if isinstance(supplied.get("policy"), dict) else {}
    for dst_k, flat_k in (
        ("start_of_document", "start_of_document"),
        ("end_of_document", "end_of_document"),
        ("notes", "policy_notes"),
        ("missing_document_parts", "missing_document_parts"),
        ("read_complete", "policy_read"),
    ):
        if dst_k in in_policy:
            policy[dst_k] = in_policy[dst_k]
        elif flat_k in supplied:
            policy[dst_k] = supplied[flat_k]

    in_sections = in_policy.get("sections") if isinstance(in_policy.get("sections"), list) else supplied.get("policy_sections")
    if isinstance(in_sections, list):
        policy["sections"] = _merge_sections(
            list(policy.get("sections") or []), in_sections, last_screen_hash
        )

    # 2. Merge `list_survey` domain (unviewed pages / remaining list items stay strictly here!)
    in_survey = supplied.get("list_survey") if isinstance(supplied.get("list_survey"), dict) else {}
    for k in ("pages_viewed", "unviewed_pages", "in_scope_records", "out_of_scope_records"):
        if k in in_survey and isinstance(in_survey[k], list):
            list_survey[k] = in_survey[k]
    # Legacy `unresolved_gaps` routed to list_survey.unviewed_pages (never pollutes policy!)
    if isinstance(supplied.get("unresolved_gaps"), list) and "unviewed_pages" not in in_survey:
        list_survey["unviewed_pages"] = supplied["unresolved_gaps"]

    # 3. Merge `record_processing` domain
    in_proc = supplied.get("record_processing") if isinstance(supplied.get("record_processing"), dict) else {}
    if isinstance(in_proc.get("records"), dict):
        for rec_id, rec_data in in_proc["records"].items():
            if isinstance(rec_data, dict):
                merged_rec = {**dict(records_map.get(rec_id) or {}), **rec_data}
                # Enforce post-save confirmation must cite an observed screen_hash
                if merged_rec.get("saved_confirmed") is True:
                    s_hash = str(merged_rec.get("saved_screen_hash") or "").strip()
                    e_hash = str(merged_rec.get("evidence_screen_hash") or "").strip()
                    if s_hash not in observed_hashes or not merged_rec.get("evidence_checked") or e_hash not in observed_hashes:
                        merged_rec["saved_confirmed"] = False
                records_map[str(rec_id)] = merged_rec
    record_processing["records"] = records_map

    # Build updated state & evaluate policy completeness independently
    updated: dict[str, Any] = {
        "evidence_screen_hash": last_screen_hash,
        "current_page": supplied.get("current_page", current.get("current_page")),
        "next_action": supplied.get("next_action", current.get("next_action")),
        "policy": policy,
        "list_survey": list_survey,
        "record_processing": record_processing,
    }
    # Keep legacy convenience mirrors synchronized for compatibility
    if "viewed_records" in supplied:
        updated["viewed_records"] = supplied["viewed_records"]
    elif "viewed_records" in current:
        updated["viewed_records"] = current["viewed_records"]
    if "remaining" in supplied:
        updated["remaining"] = supplied["remaining"]
    elif "remaining" in current:
        updated["remaining"] = current["remaining"]

    completeness = evaluate_document_completeness(updated, observed_hashes)
    if policy.get("read_complete") is True and not completeness.complete:
        policy["read_complete"] = False
    elif completeness.complete and policy.get("read_complete") is not False:
        policy["read_complete"] = True
    updated["policy_read"] = bool(policy.get("read_complete"))

    # Confirmed processed records list (only those passing post-save screenshot verification)
    confirmed_ids = [
        rid
        for rid, rdata in records_map.items()
        if isinstance(rdata, dict) and rdata.get("saved_confirmed") is True
    ]
    if confirmed_ids:
        updated["processed_records"] = sorted(confirmed_ids)
    elif isinstance(supplied.get("processed_records"), list):
        # Legacy flat processed_records only accepted if policy is complete
        updated["processed_records"] = (
            supplied["processed_records"] if completeness.complete else []
        )
    else:
        updated["processed_records"] = list(current.get("processed_records") or [])

    current.clear()
    current.update(updated)
    return True, completeness, None
