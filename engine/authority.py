"""三处同权：目录摘要 / 还原区 / 关键点表共用同一份台账 current，禁止各写各的。"""

from __future__ import annotations

from typing import Any

from engine.dial_store import read_dial
from engine.session_ledger import fingerprint, read_current

ARM_ORDER_WORD = {
    "session_first_wins": "先完成会话锁",
    "session_last_wins": "后完成会话盖",
}


def current_authority(sample_id: str) -> dict[str, Any]:
    """唯一权威出口：三个页面都从这里取当前正文归属。"""
    current = read_current(sample_id)
    dial = read_dial()
    arm = dial.get("arm")
    if current is None:
        return {
            "sample_id": sample_id,
            "has_current": False,
            "active_arm": arm,
            "session_id": None,
            "payload_fp": None,
            "epoch": None,
            "seq": None,
            "order_word": ARM_ORDER_WORD.get(arm, arm or "未选定裁决"),
        }
    return {
        "sample_id": sample_id,
        "has_current": True,
        "active_arm": current.get("arm") or arm,
        "session_id": current.get("session_id"),
        "payload_fp": current.get("payload_fp") or fingerprint(current.get("payload") or ""),
        "epoch": current.get("epoch"),
        "seq": current.get("seq"),
        "order_word": ARM_ORDER_WORD.get(current.get("arm"), current.get("arm") or ""),
        "keypoints": list(current.get("keypoints") or []),
        "payload_len": len(current.get("payload") or ""),
    }


def authority_line(sample_id: str) -> str:
    auth = current_authority(sample_id)
    if not auth["has_current"]:
        return f"当前正文：尚无会话交付（裁决：{auth['order_word']}）"
    return (
        f"当前正文归属：会话 {auth['session_id']}（{auth['order_word']}，"
        f"第 {auth['seq']} 个交付，正文指纹 {auth['payload_fp']}）"
    )


def annotate_view(view_obj: dict[str, Any], sample_id: str) -> dict[str, Any]:
    """给任意观测视图挂上同一条权威行与内部归属字段。"""
    auth = current_authority(sample_id)
    line = authority_line(sample_id)
    lines = list(view_obj.get("lines") or [])
    if line not in lines:
        lines.append(line)
    view_obj["lines"] = lines
    view_obj["active_arm"] = auth["active_arm"]
    view_obj["authority_session"] = auth["session_id"]
    view_obj["authority_fp"] = auth["payload_fp"]
    return view_obj


def crosscheck(sample_id: str, *, catalog: dict, recover: dict, keypoints: dict) -> dict[str, Any]:
    """对拍三处的权威指纹/会话是否指向同一份当前正文。

    目录是多样本表：仅当它带的权威字段属于本样本时纳入比对；
    还原区与关键点表单样本，必须与台账 current 完全一致。
    """
    auth = current_authority(sample_id)
    expect_pair = (auth["session_id"], auth["payload_fp"])
    # 目录是多样本表：逐样本的权威行才是本样本的归属；顶层字段只对应首样本，不纳入通用比对
    catalog_lines = catalog.get("lines") or []
    catalog_line_ok = any(authority_line(sample_id) in line for line in catalog_lines)
    spots = {
        "目录摘要": expect_pair if catalog_line_ok else (None, None),
        "还原区": (recover.get("authority_session"), recover.get("authority_fp")),
        "关键点表": (keypoints.get("authority_session"), keypoints.get("authority_fp")),
    }

    def _match(pair):
        return pair == expect_pair

    aligned = bool(auth["has_current"]) and catalog_line_ok and all(_match(p) for p in spots.values())
    detail_rows = [
        [name, sid or "-", fp or "-", "一致" if _match((sid, fp)) else "不一致"]
        for name, (sid, fp) in spots.items()
    ]
    return {
        "sample_id": sample_id,
        "aligned": aligned,
        "authority": auth,
        "spots": spots,
        "rows": detail_rows,
    }
