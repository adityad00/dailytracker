from __future__ import annotations

import os
import smtplib
from datetime import date
from email.message import EmailMessage
from typing import Any, Optional

import httpx

from app.database import get_conn
from app.deals import CURRENCY_META, compute_product_summary
from app.security import is_allowed_discord_webhook


def _fmt_money(amount: float, currency: str) -> str:
    sym = CURRENCY_META.get(currency, {}).get("symbol", "$")
    if currency in ("INR", "JPY"):
        return f"{sym}{round(amount):,}"
    return f"{sym}{amount:,.2f}"


async def _send_discord(webhook_url: str, message: str) -> str:
    url = webhook_url.strip() or os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        return "skipped (no webhook URL)"
    if not is_allowed_discord_webhook(url):
        return "failed (invalid webhook)"
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
            r = await client.post(url, json={"content": message})
            return "sent" if r.status_code in (200, 204) else f"failed ({r.status_code})"
    except Exception:
        return "failed (network)"


async def _send_telegram(chat_id: str, message: str) -> str:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    target_chat = chat_id.strip() or os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not target_chat:
        return "skipped (missing TELEGRAM_BOT_TOKEN or chat_id)"
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": target_chat, "text": message, "disable_web_page_preview": False},
            )
            return "sent" if r.status_code == 200 else f"failed ({r.status_code})"
    except Exception:
        return "failed (network)"


def _send_email(to_addr: str, subject: str, body: str) -> str:
    host = os.environ.get("SMTP_HOST", "").strip()
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASS", "").strip()
    sender = os.environ.get("SMTP_FROM", user).strip()
    recipient = to_addr.strip()
    if not host or not recipient or not sender:
        return "skipped (SMTP not configured)"
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = recipient
        msg.set_content(body)
        with smtplib.SMTP(host, port, timeout=10) as server:
            server.starttls()
            if user and password:
                server.login(user, password)
            server.send_message(msg)
        return "sent"
    except Exception:
        return "failed (smtp)"


async def check_and_trigger_alerts(product_id: Optional[int] = None) -> list[dict[str, Any]]:
    """
    Evaluate active price alerts. Triggers once per day when best_price <= target_price.
    Returns a list of newly triggered alert events.
    """
    today_prefix = date.today().isoformat()
    triggered: list[dict[str, Any]] = []

    with get_conn() as conn:
        if product_id is not None:
            alerts = conn.execute(
                """
                SELECT a.*, p.name AS product_name
                FROM price_alerts a
                JOIN products p ON p.id = a.product_id
                WHERE a.active = 1 AND a.product_id = ?
                """,
                (product_id,),
            ).fetchall()
        else:
            alerts = conn.execute(
                """
                SELECT a.*, p.name AS product_name
                FROM price_alerts a
                JOIN products p ON p.id = a.product_id
                WHERE a.active = 1
                """
            ).fetchall()

        candidates = []
        for a in alerts:
            if a["last_triggered_at"] and a["last_triggered_at"].startswith(today_prefix):
                continue
            prod_row = conn.execute("SELECT * FROM products WHERE id = ?", (a["product_id"],)).fetchone()
            if not prod_row:
                continue
            summary = compute_product_summary(conn, prod_row, region=a["region"])
            best_price = summary.get("best_price")
            if best_price is None or best_price > float(a["target_price"]):
                continue
            candidates.append((dict(a), summary))

    for alert, summary in candidates:
        best_price = float(summary["best_price"])
        target_price = float(alert["target_price"])
        curr = summary["currency"]
        retailer = summary.get("best_retailer") or "Retailer"
        url = summary.get("best_url") or "https://deals.pixelbugle.com"
        msg_text = (
            f"🔥 Price Drop Alert: {summary['name']} ({alert['region']})\n"
            f"Now {_fmt_money(best_price, curr)} on {retailer} "
            f"(Target: {_fmt_money(target_price, curr)})\n"
            f"Deal: {url}"
        )

        channel = alert["channel"]
        dest = alert["destination"]
        if channel == "discord":
            status = await _send_discord(dest, msg_text)
        elif channel == "telegram":
            status = await _send_telegram(dest, msg_text)
        elif channel == "email":
            status = _send_email(
                dest,
                f"Price Drop: {summary['name']} is now {_fmt_money(best_price, curr)}",
                msg_text,
            )
        else:
            status = "triggered"

        with get_conn() as conn:
            conn.execute(
                "UPDATE price_alerts SET last_triggered_at = datetime('now') WHERE id = ?",
                (alert["id"],),
            )
            conn.execute(
                """
                INSERT INTO alert_events (
                    alert_id, product_name, region, currency,
                    triggered_price, target_price, retailer, channel, delivery_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert["id"],
                    summary["name"],
                    alert["region"],
                    curr,
                    best_price,
                    target_price,
                    retailer,
                    channel,
                    status,
                ),
            )

        triggered.append(
            {
                "alert_id": alert["id"],
                "product_name": summary["name"],
                "region": alert["region"],
                "currency": curr,
                "triggered_price": best_price,
                "target_price": target_price,
                "retailer": retailer,
                "channel": channel,
                "delivery_status": status,
            }
        )

    return triggered
