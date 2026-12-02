"""对接旧接带系统（``duty_tape``）的实挂班册来源。

旧系统负责验封、分段重开与原子挂载；本模块把它**当前已验签挂载**的
duty 表行（含本任务扩展的 role/qual/seat/start/end/mounted_at 列）
翻译成岗位停用处置引擎使用的 :class:`RosterEntry`。

引擎不直接信任调用方手抄的班表：走 ``QueryEndpoint._table("duty")`` 会
复核正文哈希、制品摘要与封条器回执，且只从原子切换后的 ``current/`` 读取。
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from duty_tape.protocol import (
    build_artifact,
    dependency_pin,
    seal_artifact,
)
from duty_tape.query import QueryEndpoint
from duty_tape.receiver import RecoveryTerminal
from duty_tape.sealer import TestSealer

from .model import RosterEntry


def _parse_time(date: str, value: str, *, default: Optional[datetime] = None) -> datetime:
    value = (value or "").strip()
    if not value:
        if default is not None:
            return default
        raise ValueError("empty time")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%H:%M", "%H:%M:%S"):
        try:
            parsed = datetime.strptime(value, fmt)
            if fmt.startswith("%H"):
                d = datetime.strptime(date.strip(), "%Y-%m-%d")
                return d.replace(hour=parsed.hour, minute=parsed.minute,
                                second=parsed.second)
            return parsed
        except ValueError:
            continue
    raise ValueError(f"cannot parse roster time {value!r} (date={date!r})")


def roster_entries_from_rows(rows: List[Dict[str, str]]) -> List[RosterEntry]:
    """Parse duty CSV dict-rows (legacy columns + archive extension columns)."""
    entries: List[RosterEntry] = []
    for row in rows:
        date = (row.get("date") or "").strip()
        if not date:
            continue
        day = datetime.strptime(date, "%Y-%m-%d")
        start = _parse_time(date, row.get("start", ""), default=day.replace(hour=8))
        end = _parse_time(date, row.get("end", ""), default=day.replace(hour=18))
        mounted_raw = (row.get("mounted_at") or "").strip()
        mounted_at = _parse_time(date, mounted_raw, default=day.replace(hour=7, minute=30))
        entries.append(
            RosterEntry(
                person=(row.get("person_id") or "").strip(),
                seat=(row.get("seat") or row.get("locker_id") or "").strip(),
                role=(row.get("role") or "CUSTODIAN").strip(),
                qual=(row.get("qual") or "").strip(),
                start=start,
                end=end,
                mounted_at=mounted_at,
                cabinet=(row.get("cabinet") or "").strip() or None,
                shift=(row.get("shift") or "day").strip(),
            )
        )
    return entries


def roster_entries_from_duty_csv(body: str) -> List[RosterEntry]:
    return roster_entries_from_rows(list(csv.DictReader(io.StringIO(body))))


def load_mounted_roster(root: str | Path) -> Tuple[List[RosterEntry], List[Dict[str, Any]], Dict[str, Any]]:
    """Read the verified, currently mounted duty table from a duty-tape root.

    Returns ``(roster_entries, joined_roster_view, duty_table_meta)`` where
    ``joined_roster_view`` is the legacy query endpoint's person/locker join
    (used by the demo to prove the old system's query path still works).
    """
    q = QueryEndpoint(root)
    table = q._table("duty")  # verifies hash + receipt + mounted file
    assert table is not None
    entries = roster_entries_from_rows(table["rows"])
    joined = q.duty_roster()
    meta = {
        "artifact_id": table["entry"]["artifact_id"],
        "digest": table["entry"]["digest"],
        "batch": table["entry"]["batch"],
        "generation": table["entry"]["generation"],
    }
    return entries, joined, meta


def issue_archive_tape(
    root: str | Path,
    *,
    batch: str,
    contacts_body: str,
    lockers_body: str,
    duty_body: str,
    issued_at: str = "2026-12-01T07:20:00+08:00",
    sealer: Optional[TestSealer] = None,
    generations: Tuple[int, int, int] = (1, 1, 1),
    clock=None,
) -> RecoveryTerminal:
    """Issue a sealed contacts/lockers/duty volume and feed it into a terminal.

    The duty artifact pins the exact lockers digest, reusing the old system's
    dependency-pin rule: another batch's same-name cabinet table cannot satisfy
    this roster.
    """
    sealer = sealer or TestSealer()
    contacts = build_artifact(batch=batch, kind="contacts", generation=generations[0],
                             body=contacts_body, issued_at=issued_at)
    lockers = build_artifact(batch=batch, kind="lockers", generation=generations[1],
                             body=lockers_body, issued_at=issued_at)
    duty = build_artifact(
        batch=batch, kind="duty", generation=generations[2],
        body=duty_body, issued_at=issued_at,
        dependencies=[dependency_pin(lockers)],
    )
    for art in (contacts, lockers, duty):
        seal_artifact(art, sealer)

    term = RecoveryTerminal(root, sealer=sealer, clock=clock or (lambda: issued_at))
    from duty_tape.protocol import artifact_records

    blob = "".join(
        json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n"
        for art in (contacts, lockers, duty)
        for r in artifact_records(art)
    ).encode("utf-8")
    result = term.feed_bytes(blob)
    if result["rejected"]:
        raise RuntimeError(f"archive tape rejected: {result['rejected']}")
    return term
