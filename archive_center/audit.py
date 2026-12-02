"""只追加、带哈希链的处置审计账本。

与旧接带系统 ``duty_tape.receiver.RecoveryTerminal`` 的账本同构：
每行一个 JSON 事件，``prev_hash/event_hash`` 构成哈希链，可随时校验。
已发生的拒办、换钥、交卷、补录、撤销式处置都只追加，不改写历史。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from duty_tape.canonical import canonical_bytes, sha256_bytes


class AuditLog:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path) if path else None
        self._events: List[Dict[str, Any]] = []
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self.path.exists():
                self.path.touch()
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._events.append(json.loads(line))

    def append(self, event_type: str, **fields: Any) -> Dict[str, Any]:
        seq = len(self._events) + 1
        prev_hash = self._events[-1].get("event_hash", "sha256:GENESIS") if self._events else "sha256:GENESIS"
        event: Dict[str, Any] = {
            "seq": seq,
            "event": event_type,
            "prev_hash": prev_hash,
        }
        event.update(fields)
        event["event_hash"] = sha256_bytes(canonical_bytes(event))
        self._events.append(event)
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
                f.flush()
                os.fsync(f.fileno())
        return event

    def events(self, event_type: Optional[str] = None) -> List[Dict[str, Any]]:
        if event_type is None:
            return list(self._events)
        return [e for e in self._events if e.get("event") == event_type]

    def verify(self) -> Dict[str, Any]:
        prev_hash = "sha256:GENESIS"
        for lineno, event in enumerate(self._events, 1):
            if event.get("prev_hash") != prev_hash:
                return {"valid": False, "events": len(self._events), "error": f"prev_hash mismatch at {lineno}"}
            claimed = event.get("event_hash")
            body = {k: v for k, v in event.items() if k != "event_hash"}
            if claimed != sha256_bytes(canonical_bytes(body)):
                return {"valid": False, "events": len(self._events), "error": f"event_hash mismatch at {lineno}"}
            prev_hash = claimed
        return {"valid": True, "events": len(self._events), "tip": prev_hash}
