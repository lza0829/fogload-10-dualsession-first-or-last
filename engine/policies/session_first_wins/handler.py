"""先会话锁：先完成到可交付态的会话锁死当前正文，后完成的只入历史、不得覆盖。"""

from __future__ import annotations

from typing import Any

from engine.policies._common import apply_with_rule
from engine.session_ledger import RULE_FIRST

ARM = "session_first_wins"


def apply(bundle: dict[str, Any]) -> dict[str, Any]:
    return apply_with_rule(bundle, ARM, RULE_FIRST)
