"""关键点对读：动态出现的标志串是否覆盖期望集合。"""

from __future__ import annotations

from engine.authority import authority_line, current_authority
from engine.catalog import get_sample, load_expected
from engine.dynamic_trace import run_dynamic
from engine.present import lines_of, table, view
from engine.policy_runtime import apply_to_bundle


def compare_keypoints(sample_id: str, dynamic: dict | None = None) -> dict:
    meta = get_sample(sample_id)
    expected = load_expected(sample_id)
    want = list(expected.get("keypoints") or [])
    dyn = dynamic if dynamic is not None else run_dynamic(sample_id)
    got = list(dyn.get("keypoints") or [])
    missing = [k for k in want if k not in got]
    extra = [k for k in got if k not in want]
    ok = not missing

    rows = []
    for k in want:
        rows.append([k, "命中" if k in got else "缺失"])
    for k in extra:
        rows.append([k, "多余"])

    auth = current_authority(sample_id)
    current_keys = set(auth.get("keypoints") or [])
    summary = (
        f"{meta['name']} 关键点对读：期望 {len(want)}，命中 {len(want) - len(missing)}，"
        f"缺失 {len(missing)}，多余 {len(extra)}"
    )
    out = view(
        "关键点对读",
        summary,
        lines=lines_of(
            f"缺失：{'、'.join(missing) if missing else '无'}",
            f"多余：{'、'.join(extra) if extra else '无'}",
            authority_line(sample_id),
            "当前正文携带关键点：" + ("、".join(sorted(current_keys)) if current_keys else "（无当前交付）"),
        ),
        table_data=table(["关键点", "结果"], rows or [["（无）", "-"]]),
    )
    out.update({"ok": ok, "sample_id": sample_id, "missing": missing, "got": got})
    # 与还原区、目录摘要取同一份台账 current；本包非动态迹，不触发二次提交
    out = apply_to_bundle(out)
    return out
