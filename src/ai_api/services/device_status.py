"""What the Codex helper on a member's own computer shows (spec 068).

The wording and the choice of what is worth a notification live here, so that
changing them needs no new program on anyone's computer.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.config import get_settings
from ai_api.services import spending

LOGOUT_WARNING = timedelta(minutes=30)
TOP_MODELS = 5


def _month_day(iso: str) -> str:
    return f"{int(iso[5:7])} 月 {int(iso[8:10])} 日"


def _headline(s: dict[str, Any]) -> str:
    q = s["quota"]
    if q["percent"] is None:
        return "本月額度計算中"
    return f"本月已用 {q['percent']}%"  # the bar under it, in programs already installed, fills up


def _detail(q: dict[str, Any]) -> str:
    status, resets = q["status"], _month_day(q["resets_on"])
    if status == "not_started":
        return "最晚一小時內會顯示還剩幾 %。"
    if status == "exhausted":
        return "年度預算已用完，所有模型都暫停。請向管理員詢問何時恢復。"
    if status == "saving":
        return f"本月預算只夠大家使用主力模型，其他模型暫停到 {resets}。"
    if status == "org_stopped":
        return "你所屬組織的年度額度已用完，所有模型都停止。"
    if status == "org_saving":
        return "你所屬組織的年度額度已用完，目前只能使用主力模型。"
    if status == "stopped":
        return "所有模型都已停止。需要繼續使用請找主辦人。"
    sources = q["sources"]
    if sources and all(x["kind"] == "group" for x in sources):
        return "用完後所有模型都會停止。"
    return f"{resets}重新計算。用完後主力模型照常可用。"


def notices(s: dict[str, Any], expires_at: datetime | None, now: datetime) -> list[dict[str, str]]:
    """Each id stands for one event: the helper shows it once."""
    q, out = s["quota"], []
    month, day = s["month_start"][:7], spending.local_day_start(now).date().isoformat()

    def add(key: str, title: str, text: str) -> None:
        out.append({"id": key, "title": title, "text": text})

    if q["status"] in ("exhausted", "saving", "org_stopped", "org_saving", "stopped"):
        add(f"{q['status']}-{month}", "可用的模型改變了", _detail(q))
    elif q["percent"] is not None and q["percent"] >= 100:
        add(f"used-100-{month}", "本月額度用完了", _detail(q))
    elif q["percent"] is not None and q["percent"] >= 80:
        add(f"used-80-{month}", f"本月額度已用 {q['percent']}%", _detail(q))
    if s["slowed"]:
        add(f"slowed-{day}", "用得非常快，現在會慢一點", "每次呼叫會多等幾秒，用量降下來就會自動恢復。")
    elif s["alert"]:
        add(f"unusual-{day}", "今天用得比平常多", "如果不是你本人，請到平台撤回可疑的金鑰。")
    if expires_at is not None and now < expires_at <= now + LOGOUT_WARNING:
        add(f"logout-{expires_at.isoformat()}", "快要自動登出了", "這是公用電腦，30 分鐘內會登出。要繼續使用請再登入一次。")
    return out


async def device_status(
    db: AsyncSession, *, member_id: str, name: str, kind: str, expires_at: datetime | None
) -> dict[str, Any]:
    s = await spending.member_spending(db, member_id)
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    return {
        "name": name,
        "computer": "public" if kind == "public_device" else "own",
        "expires_at": expires_at.isoformat() if expires_at else None,
        "percent": s["quota"]["percent"],
        "headline": _headline(s),
        "detail": _detail(s["quota"]),
        "slowed": s["slowed"],
        "models": [
            {"name": m["display_name"] or m["model"], "percent": m["percent"]} for m in s["models"][:TOP_MODELS]
        ],
        "notices": notices(s, expires_at, spending.utcnow()),
        "page": get_settings().base_url.rstrip("/") + "/dashboard",
    }
