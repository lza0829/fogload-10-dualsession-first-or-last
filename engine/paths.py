from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = Path(os.environ.get("FOGLOAD_SAMPLES", str(ROOT / "samples")))
BIN_DIR = SAMPLES / "bin"
SRC_DIR = SAMPLES / "src"
EXPECTED_DIR = SAMPLES / "expected"
RUNS_DIR = Path(os.environ.get("FOGLOAD_RUNS", str(ROOT / "data" / "runs")))
# 会话台账（当前正文/历史）目录，允许测试用环境变量隔离开
LEDGER_DIR = Path(os.environ.get("FOGLOAD_LEDGER", str(ROOT / "data" / "session_ledger")))
