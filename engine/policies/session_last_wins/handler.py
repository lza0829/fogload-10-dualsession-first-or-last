"""后会话盖：后完成到可交付态的会话覆盖当前正文，先完成的只留历史、不得再当当前交付。"""

from __future__ import annotations

from typing import Any

from engine.policies._common import apply_with_rule
from engine.session_ledger import RULE_LAST

ARM = "session_last_wins"


def apply(bundle: dict[str, Any]) -> dict[str, Any]:
    return apply_with_rule(bundle, ARM, RULE_LAST)
