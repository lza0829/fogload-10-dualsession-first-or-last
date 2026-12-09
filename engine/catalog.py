"""样本目录：登记可分析样本与期望明文/关键点（期望不进静态扫读路径）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from engine.paths import BIN_DIR, EXPECTED_DIR
from engine.present import table, view
from engine.authority import authority_line, current_authority

# 样本元数据：观测用白话说明；真正明文在 expected/ 且仅合取/动态路径使用
SAMPLES: List[Dict[str, Any]] = [
    {
        "id": "alpha",
        "name": "晨雾样本",
        "binary": "sample_alpha",
        "blurb": "入口附近看不到可读正文，运行后才在堆上拼出一段说明文字。",
        "obfuscation": "逐字节异或 + 运行时拼表",
    },
    {
        "id": "beta",
        "name": "夜雾样本",
        "binary": "sample_beta",
        "blurb": "关键口令与标志串被拆成两段延迟合并，静态扫字符串会落空。",
        "obfuscation": "分段延迟合并",
    },
]


def _expected_path(sample_id: str) -> Path:
    return EXPECTED_DIR / f"{sample_id}.json"


def load_expected(sample_id: str) -> dict:
    path = _expected_path(sample_id)
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def binary_path(sample_id: str) -> Path:
    meta = get_sample(sample_id)
    return BIN_DIR / meta["binary"]


def get_sample(sample_id: str) -> dict:
    for s in SAMPLES:
        if s["id"] == sample_id:
            return dict(s)
    raise KeyError(sample_id)


def list_samples_view() -> dict:
    rows = []
    authority_lines = []
    for s in SAMPLES:
        b = BIN_DIR / s["binary"]
        auth = current_authority(s["id"])
        if auth["has_current"]:
            current_cell = f"会话 {auth['session_id']} / 指纹 {auth['payload_fp']}"
            authority_lines.append(f"{s['name']}：" + authority_line(s["id"]))
        else:
            current_cell = "尚无交付"
            authority_lines.append(f"{s['name']}：" + authority_line(s["id"]))
        rows.append(
            [
                s["name"],
                s["id"],
                "已编译" if b.is_file() else "待编译",
                s["obfuscation"],
                current_cell,
            ]
        )
    out = view(
        "样本目录",
        f"共 {len(SAMPLES)} 份混淆样本，静态路径看不到明文。",
        lines=[f"{s['name']}：{s['blurb']}" for s in SAMPLES] + authority_lines,
        table_data=table(["名称", "编号", "二进制", "混淆手法", "当前正文归属"], rows),
    )
    # 单样本场景（观测页默认 alpha）给一个统一权威字段，便于三处对拍
    if SAMPLES:
        auth = current_authority(SAMPLES[0]["id"])
        out["active_arm"] = auth["active_arm"]
        out["authority_session"] = auth["session_id"]
        out["authority_fp"] = auth["payload_fp"]
    return out
