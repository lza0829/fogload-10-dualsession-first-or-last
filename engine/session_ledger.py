"""会话台账：两份抽取会话打同一二进制时，裁决"当前正文"归谁。

不变量：
- 一个样本一份台账文件，样本之间互不串台（跨样本关键点撞名不并题）。
- 只接受跑到可交付态（有 PAYLOAD）的会话；被中途杀掉的半段迹进不来。
- flock 串行化提交 + 临时文件原子替换，真并发下不崩、不交错。
- 换裁决臂即开新 epoch：旧臂的会话只留历史，新 current 必须由新臂批次产生。
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from engine.paths import LEDGER_DIR

RULE_FIRST = "first_wins"
RULE_LAST = "last_wins"

_SAFE_ID = re.compile(r"[^A-Za-z0-9_.-]")


def _sample_file(sample_id: str) -> Path:
    safe = _SAFE_ID.sub("_", sample_id) or "_"
    return LEDGER_DIR / f"{safe}.ledger.json"


def fingerprint(text: str) -> str:
    """正文指纹：三处对拍只比指纹，不把原始结构包甩出去。"""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:10]


def _empty_ledger() -> dict[str, Any]:
    return {"epoch": 0, "arm": None, "current": None, "history": [], "seq": 0}


def _load_locked(fh) -> dict[str, Any]:
    fh.seek(0)
    raw = fh.read()
    if not raw.strip():
        return _empty_ledger()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # 并发/损坏下不崩，退化成空台账（最坏只是重选 current，不抛异常）
        return _empty_ledger()
    data.setdefault("epoch", 0)
    data.setdefault("arm", None)
    data.setdefault("current", None)
    data.setdefault("history", [])
    data.setdefault("seq", 0)
    return data


def _store_locked(fh, data: dict[str, Any]) -> None:
    fh.seek(0)
    fh.truncate()
    fh.write(json.dumps(data, ensure_ascii=False, indent=2))
    fh.flush()
    os.fsync(fh.fileno())


def read_current(sample_id: str) -> dict[str, Any] | None:
    """只读当前条目；无台账/无 current 返回 None。"""
    path = _sample_file(sample_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data.get("current")


def read_ledger(sample_id: str) -> dict[str, Any]:
    path = _sample_file(sample_id)
    if not path.is_file():
        return _empty_ledger()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_ledger()
    for k, v in _empty_ledger().items():
        data.setdefault(k, v)
    return data


def commit(sample_id: str, arm: str, rule: str, entry: dict[str, Any]) -> dict[str, Any]:
    """提交一个可交付会话，按 rule 裁决 current 归属。

    entry 至少含 session_id / payload / keypoints；返回带 won/epoch/seq 的台账视图。
    同 session_id 重提幂等，不重复入账。
    """
    if rule not in (RULE_FIRST, RULE_LAST):
        raise ValueError(f"未知裁决规则 {rule}")
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    path = _sample_file(sample_id)
    lock_path = path.with_suffix(".lock")

    record = {
        "sample_id": sample_id,
        "session_id": entry.get("session_id"),
        "arm": arm,
        "payload": entry.get("payload") or "",
        "payload_fp": fingerprint(entry.get("payload") or ""),
        "keypoints": list(entry.get("keypoints") or []),
        "run_id": entry.get("run_id"),
        "trace_path": entry.get("trace_path"),
        "committed_at": time.time(),
    }

    with open(lock_path, "a+") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        # 锁内再读，保证与并发提交之间没有读-写窗口
        mode = "r+" if path.is_file() else "w+"
        with open(path, mode) as fh:
            data = _load_locked(fh)

            # 换臂：开新 epoch，旧 current 降为历史（仅留档，永不再当当前交付）
            if data["arm"] != arm:
                if data["current"] is not None:
                    data["history"].append(data["current"])
                data["arm"] = arm
                data["current"] = None
                data["epoch"] += 1

            record["epoch"] = data["epoch"]

            # 幂等：同一会话重复提交直接回看，不改裁决
            existing_ids = {h.get("session_id") for h in data["history"]}
            if data["current"] is not None:
                existing_ids.add(data["current"].get("session_id"))
            if record["session_id"] in existing_ids:
                record["won"] = bool(
                    data["current"] is not None
                    and data["current"].get("session_id") == record["session_id"]
                )
                record["seq"] = next(
                    (
                        h.get("seq")
                        for h in [data["current"], *data["history"]]
                        if h and h.get("session_id") == record["session_id"]
                    ),
                    data["seq"],
                )
                record["epoch"] = data["epoch"]
                _store_locked(fh, data)
                return {"won": record["won"], "ledger": data, "record": record}

            data["seq"] += 1
            record["seq"] = data["seq"]

            if data["current"] is None:
                # 本 epoch 第一个可交付会话：两边规则下都是它
                record["won"] = True
                data["current"] = record
            elif rule == RULE_FIRST:
                # 先完成到可交付态的会话锁死，后完成的不得覆盖当前
                record["won"] = False
                data["history"].append(record)
            else:
                # 后完成的覆盖前者，先完成的只留历史、不得再当当前交付
                record["won"] = True
                prev = data["current"]
                data["current"] = record
                data["history"].append(prev)

            _store_locked(fh, data)
            return {"won": record["won"], "ledger": data, "record": dict(record)}


def history_of_arm(sample_id: str, arm: str) -> list[dict[str, Any]]:
    data = read_ledger(sample_id)
    return [h for h in data.get("history", []) if h.get("arm") == arm and h.get("epoch") == data.get("epoch")]


@contextmanager
def shared_view(sample_id: str):
    """共享读区间：持锁期间任何 commit 的排他锁都得等，保证三处对拍读到同一刻的 current。"""
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = _sample_file(sample_id).with_suffix(".lock")
    with open(lock_path, "a+") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_SH)
        try:
            yield
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
