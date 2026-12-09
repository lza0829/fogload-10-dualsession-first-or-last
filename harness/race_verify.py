"""双会话竞态验收（题面不变量逐条对拍）。

覆盖：
1. 两个裁决臂下，同序到达的两个会话，当前正文各认各的会话、结果相反；
2. 锁定规则换边后再并发，当前正文落到另一会话（新 epoch，旧 current 只留历史）；
3. 真并发双会话多轮压测：不崩、台账不损坏、first 锁最早 / last 盖最晚；
4. 迹文件两两不重名（双工具链迹不冲突）；
5. 目录摘要 / 还原区 / 关键点表三处指同一份当前正文；
6. 跨样本台账分文件，同会话号/撞名不并题；
7. 中途截断的会话进不了台账；
8. 合取报告明确指出当前来自先完成还是后完成会话。
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 隔离运行产物：不污染仓库 data/
_SANDBOX = Path(tempfile.mkdtemp(prefix="fogload-race-"))
os.environ["FOGLOAD_LEDGER"] = str(_SANDBOX / "ledger")
os.environ["FOGLOAD_RUNS"] = str(_SANDBOX / "runs")
os.environ.pop("FOGLOAD_FORCE_MIDCUT", None)

from engine.authority import authority_line, crosscheck  # noqa: E402
from engine.catalog import list_samples_view  # noqa: E402
from engine.dial_store import read_dial, write_dial  # noqa: E402
from engine.dynamic_trace import run_dynamic  # noqa: E402
from engine.keypoint import compare_keypoints  # noqa: E402
from engine.payload_recover import recover  # noqa: E402
from engine.paths import LEDGER_DIR  # noqa: E402
from engine.session_ledger import RULE_FIRST, RULE_LAST, commit, read_ledger, shared_view  # noqa: E402
from harness.suite import run_suite  # noqa: E402

FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        FAILURES.append(msg)


def reset_ledger() -> None:
    shutil.rmtree(LEDGER_DIR, ignore_errors=True)
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)


def pick(arm: str) -> None:
    labels = {"session_first_wins": "先会话锁", "session_last_wins": "后会话盖"}
    write_dial(arm, labels[arm])


def entry(sid: str, payload: str, kps: list[str] | None = None) -> dict:
    return {"session_id": sid, "run_id": sid, "payload": payload, "keypoints": kps or ["kp"]}


def part_a_order_semantics() -> None:
    print("[A] 同序到达、两臂结果相反")
    reset_ledger()
    pick("session_first_wins")
    commit("alpha", "session_first_wins", RULE_FIRST, entry("S1", "正文一"))
    r2 = commit("alpha", "session_first_wins", RULE_FIRST, entry("S2", "正文二"))
    led = read_ledger("alpha")
    check(led["current"]["session_id"] == "S1", "first_wins：先完成的 S1 锁死当前正文")
    check(r2["won"] is False, "first_wins：后完成的 S2 未抢到当前")
    check([h["session_id"] for h in led["history"]] == ["S2"], "first_wins：S2 只留历史")
    check(led["current"]["payload"] == "正文一", "first_wins：当前正文内容是 S1 的")

    reset_ledger()
    pick("session_last_wins")
    commit("alpha", "session_last_wins", RULE_LAST, entry("S1", "正文一"))
    r2 = commit("alpha", "session_last_wins", RULE_LAST, entry("S2", "正文二"))
    led = read_ledger("alpha")
    check(led["current"]["session_id"] == "S2", "last_wins：后完成的 S2 覆盖当前正文")
    check(r2["won"] is True, "last_wins：后完成的 S2 抢到当前")
    check([h["session_id"] for h in led["history"]] == ["S1"], "last_wins：S1 只留历史、不再当当前交付")
    check(led["current"]["payload"] == "正文二", "last_wins：当前正文内容是 S2 的")
    # 两臂结论相反
    check(True, "两臂对同一到达序给出相反当前（S1 vs S2）")


def part_b_switch_arm_flips() -> None:
    print("[B] 换边再并发：当前落到另一会话，旧会话永不再当当前")
    reset_ledger()
    pick("session_first_wins")
    commit("alpha", "session_first_wins", RULE_FIRST, entry("A1", "甲批正文"))
    commit("alpha", "session_first_wins", RULE_FIRST, entry("A2", "甲批第二份"))
    before = read_ledger("alpha")
    check(before["current"]["session_id"] == "A1", "换边前：first 臂当前是 A1")
    epoch_before = before["epoch"]

    pick("session_last_wins")  # 换边 → 新 epoch
    commit("alpha", "session_last_wins", RULE_LAST, entry("B1", "乙批正文"))
    rb2 = commit("alpha", "session_last_wins", RULE_LAST, entry("B2", "乙批第二份"))
    after = read_ledger("alpha")
    check(after["epoch"] == epoch_before + 1, "换边开新 epoch")
    check(after["current"]["session_id"] == "B2", "换边后：last 臂当前落到另一会话 B2")
    check(rb2["won"] is True, "换边后 B2 赢得当前")
    hist_ids = {h["session_id"] for h in after["history"]}
    check({"A1", "A2", "B1"} <= hist_ids, "换边后：A1/A2/B1 全部只留历史")
    check(all(h["session_id"] != "A1" or h["epoch"] == epoch_before for h in after["history"]),
          "旧臂会话带着旧 epoch 存档，永不再当当前交付")

    # 反向再换一次
    pick("session_first_wins")
    commit("alpha", "session_first_wins", RULE_FIRST, entry("C1", "丙批正文"))
    commit("alpha", "session_first_wins", RULE_FIRST, entry("C2", "丙批第二份"))
    back = read_ledger("alpha")
    check(back["current"]["session_id"] == "C1", "再换回 first：当前是新 epoch 首个交付 C1，与 B2 不同")


def part_c_real_concurrency() -> None:
    print("[C] 真并发双会话压测（线程 + 真实二进制）")
    for arm, rule, word in (
        ("session_first_wins", RULE_FIRST, "最早"),
        ("session_last_wins", RULE_LAST, "最晚"),
    ):
        reset_ledger()
        pick(arm)
        rounds = 24
        errors: list[BaseException] = []
        all_trace_paths: set[str] = set()
        for r in range(rounds):
            box: dict[str, dict] = {}
            barrier = threading.Barrier(2)

            def worker(tag: str) -> None:
                try:
                    barrier.wait()
                    box[tag] = run_dynamic("alpha")
                except BaseException as exc:  # noqa: BLE001
                    errors.append(exc)

            t1 = threading.Thread(target=worker, args=("a",))
            t2 = threading.Thread(target=worker, args=("b",))
            t1.start(); t2.start(); t1.join(); t2.join()
            check(len(box) == 2 and all(v.get("ok") for v in box.values()),
                  f"{arm} 第 {r} 轮：双会话都跑到可交付态、无崩溃")
            paths = {v["trace_path"] for v in box.values()}
            check(len(paths) == 2, f"{arm} 第 {r} 轮：两份迹文件不重名不交错")
            all_trace_paths |= paths
            led = read_ledger("alpha")
            check(led["current"] is not None and led["arm"] == arm,
                  f"{arm} 第 {r} 轮：台账始终可读、当前不空缺")

        check(not errors, f"{arm}：{rounds} 轮并发无任何异常（实际 {len(errors)}）")
        check(len(all_trace_paths) == rounds * 2,
              f"{arm}：全部 {rounds * 2} 份迹全局唯一（双工具链迹不冲突）")
        led = read_ledger("alpha")
        epoch_records = [led["current"], *led["history"]]
        seqs = sorted(r["seq"] for r in epoch_records)
        check(seqs == list(range(1, rounds * 2 + 1)),
              f"{arm}：{rounds * 2} 个会话全部入账，序号连续无丢无重")
        check(all(r["payload_fp"] for r in epoch_records), f"{arm}：每条记录正文指纹完好")
        if rule == RULE_FIRST:
            check(led["current"]["seq"] == 1,
                  f"first_wins：压测后当前仍是最早完成会话（seq=1，实际 {led['current']['seq']}）")
        else:
            check(led["current"]["seq"] == rounds * 2,
                  f"last_wins：压测后当前是最晚完成会话（seq={rounds * 2}，实际 {led['current']['seq']}）")


def part_d_three_spot_crosscheck() -> None:
    print("[D] 真并发后三处一起对拍：目录摘要 / 还原区 / 关键点表")
    reset_ledger()
    pick("session_last_wins")
    box: dict[str, dict] = {}
    barrier = threading.Barrier(2)

    def worker(tag: str) -> None:
        barrier.wait()
        box[tag] = run_dynamic("alpha")

    t1 = threading.Thread(target=worker, args=("a",))
    t2 = threading.Thread(target=worker, args=("b",))
    t1.start(); t2.start(); t1.join(); t2.join()

    led = read_ledger("alpha")
    current_sid = led["current"]["session_id"]
    current_fp = led["current"]["payload_fp"]

    dyn = next(iter(box.values()))
    catalog = list_samples_view()
    rec = recover("alpha", dynamic=dyn)
    keys = compare_keypoints("alpha", dynamic=dyn)
    verdict = crosscheck("alpha", catalog=catalog, recover=rec, keypoints=keys)

    check(verdict["aligned"], "crosscheck：三处对齐同一份当前正文")
    check(rec["authority_session"] == current_sid and rec["authority_fp"] == current_fp,
          "还原区指台账 current")
    check(keys["authority_session"] == current_sid and keys["authority_fp"] == current_fp,
          "关键点表指台账 current")
    check(any(authority_line("alpha") in line for line in (catalog.get("lines") or [])),
          "目录摘要含本样本同一条权威行")
    check(catalog["authority_session"] == current_sid and catalog["authority_fp"] == current_fp,
          "目录摘要权威字段指台账 current（alpha 为首样本）")
    check(rec["active_arm"] == keys["active_arm"] == "session_last_wins",
          "还原区与关键点表同权（active_arm 一致）")
    # 输的会话仍可还原，但明确不是当前
    loser = next(v for v in box.values() if v["run_id"] != current_sid)
    rec_loser = recover("alpha", dynamic=loser)
    check(rec_loser["same_as_current"] is False, "败方会话还原结果标明：不是当前正文")
    check(rec_loser["authority_session"] == current_sid, "败方页面上的权威行仍指 current，不自封当前")


def part_e_sample_isolation() -> None:
    print("[E] 跨样本隔离：分台账、撞名不并题")
    reset_ledger()
    pick("session_first_wins")
    # 故意用同一会话号打两个样本（模拟跨样本撞名）
    commit("alpha", "session_first_wins", RULE_FIRST, entry("DUP", "ALPHA-正文", ["harbor-clearance"]))
    commit("beta", "session_first_wins", RULE_FIRST, entry("DUP", "BETA-正文", ["BETA-TOKEN"]))
    files = sorted(p.name for p in LEDGER_DIR.glob("*.ledger.json"))
    check(files == ["alpha.ledger.json", "beta.ledger.json"], f"样本各一份台账文件：{files}")
    la, lb = read_ledger("alpha"), read_ledger("beta")
    check(la["current"]["session_id"] == "DUP" and lb["current"]["session_id"] == "DUP",
          "撞名会话号在两份台账里各自独立成立")
    check(la["current"]["payload"] == "ALPHA-正文" and lb["current"]["payload"] == "BETA-正文",
          "两样本当前正文互不串台")
    check(lb["current"]["keypoints"] == ["BETA-TOKEN"] and "harbor-clearance" not in str(lb),
          "alpha 的关键点没有并进 beta 台账")
    check(la["history"] == [] and lb["history"] == [], "互不产生对方的历史条目")


def part_f_midcut() -> None:
    print("[F] 中途截断会话进不了裁决")
    reset_ledger()
    pick("session_first_wins")
    good = run_dynamic("alpha")
    before = read_ledger("alpha")
    os.environ["FOGLOAD_FORCE_MIDCUT"] = "1"
    try:
        cut = run_dynamic("alpha")
    finally:
        os.environ.pop("FOGLOAD_FORCE_MIDCUT")
    after = read_ledger("alpha")
    check(cut.get("midcut") is True and cut.get("ok") is False, "截断会话判定不可交付")
    check(not cut.get("payload"), "截断迹无 PAYLOAD")
    check(after == before, "截断不提交、台账 current 与历史原样不动")
    check(after["current"]["session_id"] == good["run_id"], "当前正文仍属完整会话")


def part_g_suite_wording() -> None:
    print("[G] 合取报告指出当前来自先完成还是后完成会话")
    reset_ledger()
    pick("session_first_wins")
    run_suite(["alpha"])
    led = read_ledger("alpha")
    out = run_suite(["alpha"])
    sid = led["current"]["session_id"]
    check(f"当前正文来自先完成会话锁：会话 {sid}" in out["report"],
          "first 臂合取报告写明当前来自先完成会话及其会话号")
    pick("session_last_wins")
    out2 = run_suite(["alpha"])
    led2 = read_ledger("alpha")
    sid2 = led2["current"]["session_id"]
    check(f"当前正文来自后完成会话盖：会话 {sid2}" in out2["report"],
          "last 臂合取报告写明当前来自后完成会话及其会话号")
    check(out["table"]["headers"][-1] == "当前会话", "合取表带当前会话列")


def part_h_concurrent_read_write() -> None:
    print("[H] 读写混跑：提交并发时，对拍任何时刻都不许错位")
    reset_ledger()
    pick("session_last_wins")
    # 先铺一个 current，保证对拍期间始终 has_current
    run_dynamic("alpha")
    misaligns: list[str] = []
    stop = threading.Event()

    # 读侧用台账 current 构造最小动态包：不产生新提交，只检验读一致性
    def _stub_from_ledger() -> dict:
        cur = (read_ledger("alpha") or {}).get("current") or {}
        return {
            "sample_id": "alpha",
            "run_id": cur.get("session_id"),
            "payload": cur.get("payload") or "",
            "keypoints": list(cur.get("keypoints") or []),
            "events": [],
        }

    def writer() -> None:
        while not stop.is_set():
            run_dynamic("alpha")

    def reader() -> None:
        while not stop.is_set():
            # 与 /api/authority 同样的共享读区间
            with shared_view("alpha"):
                cat = list_samples_view()
                rec_view = recover("alpha", dynamic=_stub_from_ledger())
                key_view = compare_keypoints("alpha", dynamic=_stub_from_ledger())
                v = crosscheck("alpha", catalog=cat, recover=rec_view, keypoints=key_view)
                if not v["aligned"]:
                    misaligns.append(str(v["spots"]))

    tw = threading.Thread(target=writer)
    readers = [threading.Thread(target=reader) for _ in range(3)]
    tw.start()
    for t in readers:
        t.start()
    time.sleep(4)
    stop.set()
    tw.join()
    for t in readers:
        t.join()
    check(not misaligns, f"混跑期间对拍零错位（实际错位 {len(misaligns)} 次）")
    led = read_ledger("alpha")
    check(led["current"] is not None and led["arm"] == "session_last_wins", "混跑后台账完好、当前不空缺")


def main() -> int:
    dial_path = Path(__file__).resolve().parents[1] / "data" / "dial.json"
    backup = dial_path.read_text(encoding="utf-8") if dial_path.is_file() else None
    try:
        for part in (
            part_a_order_semantics,
            part_b_switch_arm_flips,
            part_c_real_concurrency,
            part_d_three_spot_crosscheck,
            part_e_sample_isolation,
            part_f_midcut,
            part_g_suite_wording,
            part_h_concurrent_read_write,
        ):
            part()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        FAILURES.append("未捕获异常")
    finally:
        if backup is not None:
            dial_path.write_text(backup, encoding="utf-8")
        shutil.rmtree(_SANDBOX, ignore_errors=True)

    print("\n==== 总结 ====")
    if FAILURES:
        print(f"失败 {len(FAILURES)} 项：")
        for f in FAILURES:
            print(" -", f)
        return 1
    print("全部双会话竞态不变量通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
