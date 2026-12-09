"""荷载还原：从动态迹拼出正文，并与期望对读。"""

from __future__ import annotations

from engine.authority import authority_line, current_authority
from engine.catalog import get_sample, load_expected
from engine.dynamic_trace import run_dynamic
from engine.present import lines_of, table, view
from engine.policy_runtime import apply_to_bundle


def recover(sample_id: str, dynamic: dict | None = None) -> dict:
    meta = get_sample(sample_id)
    expected = load_expected(sample_id)
    dyn = dynamic if dynamic is not None else run_dynamic(sample_id)
    got = (dyn.get("payload") or "").strip()
    want = (expected.get("payload_text") or "").strip()
    match = bool(got) and got == want

    auth = current_authority(sample_id)
    # "同一份"比会话归属而非正文文字：同一二进制两个会话还原出的文字天然相同
    this_session = dyn.get("run_id")
    same_as_current = bool(auth["has_current"]) and bool(got) and this_session == auth["session_id"]
    summary = (
        f"{meta['name']} 荷载还原{'一致' if match else '不一致'}；"
        f"得到长度 {len(got)}，期望长度 {len(want)}"
    )
    out = view(
        "荷载还原",
        summary,
        lines=lines_of(
            f"本会话还原正文：{got or '（空）'}",
            f"期望正文：{want or '（空）'}",
            "来源：动态调试迹中的 PAYLOAD 行",
            authority_line(sample_id),
            "本会话与当前正文：" + ("同一会话交付" if same_as_current else "不同会话（本份仅作历史/未交付）"),
        ),
        table_data=table(
            ["项", "内容"],
            [
                ["样本", meta["name"]],
                ["是否一致", "是" if match else "否"],
                ["动态阶段数", str(len(dyn.get("events") or []))],
                ["当前正文指纹", auth["payload_fp"] or "-"],
            ],
        ),
    )
    out.update(
        {
            "ok": match,
            "sample_id": sample_id,
            "got": got,
            "want": want,
            "dynamic": dyn,
            "policy_applied": False,
            "active_arm": None,
            "same_as_current": same_as_current,
        }
    )
    # 动态迹若已在 run_dynamic 内提交过则幂等；这里统一过一遍裁决面并挂权威归属
    out = apply_to_bundle(out)
    return out
