"""两个裁决臂共用的提交/标注逻辑。"""

from __future__ import annotations

from typing import Any

from engine.authority import annotate_view
from engine.session_ledger import commit


def _is_deliverable_dynamic(bundle: dict[str, Any]) -> bool:
    # 只有动态迹自己产出的包、且确实跑出 PAYLOAD，才算"跑到可交付态"
    return bool(
        bundle.get("trace_path")
        and bundle.get("run_id")
        and bundle.get("payload")
        and bundle.get("sample_id")
    )


def apply_with_rule(bundle: dict[str, Any], arm: str, rule: str) -> dict[str, Any]:
    out = dict(bundle)
    sample_id = bundle.get("sample_id")

    won = None
    ledger_seq = None
    if _is_deliverable_dynamic(bundle):
        verdict = commit(
            sample_id,
            arm,
            rule,
            {
                "session_id": bundle.get("run_id"),
                "run_id": bundle.get("run_id"),
                "payload": bundle.get("payload"),
                "keypoints": list(bundle.get("keypoints") or []),
                "trace_path": bundle.get("trace_path"),
            },
        )
        won = verdict["won"]
        ledger_seq = verdict["record"].get("seq")
        out["session_won_current"] = won
        out["session_seq"] = ledger_seq

    if sample_id:
        annotate_view(out, sample_id)
        out["active_arm"] = arm
        out["policy_applied"] = True
    return out
