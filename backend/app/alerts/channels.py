"""Notification channel adapters (Telegram, Web Push, Email, opt-in SMS/WhatsApp).

SMS and WhatsApp adapters are disabled by default to avoid unexpected messaging
costs and to enforce explicit user opt-in and India TRAI DLT / WhatsApp consent rules.
"""

from __future__ import annotations

import os
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any

import httpx


@dataclass
class DeliveryRecord:
    channel: str
    recipient_id: str
    status: str
    detail: str = ""


class ChannelDispatcher:
    def __init__(self, dry_run: bool = True) -> None:
        self.dry_run = dry_run
        self.telegram_token = os.getenv("NEERMATTAM_TELEGRAM_TOKEN", "")
        self.smtp_host = os.getenv("NEERMATTAM_SMTP_HOST", "")
        self.smtp_port = int(os.getenv("NEERMATTAM_SMTP_PORT", "587"))
        self.smtp_user = os.getenv("NEERMATTAM_SMTP_USER", "")
        self.smtp_pass = os.getenv("NEERMATTAM_SMTP_PASS", "")
        self.enable_sms = os.getenv("NEERMATTAM_ENABLE_SMS", "false").lower() == "true"
        self.enable_whatsapp = os.getenv("NEERMATTAM_ENABLE_WHATSAPP", "false").lower() == "true"
        self.sent_log: list[DeliveryRecord] = []

    def send_telegram(self, chat_id: str, text: str) -> DeliveryRecord:
        if self.dry_run or not self.telegram_token:
            rec = DeliveryRecord("telegram", chat_id, "queued_dry_run", text[:120])
            self.sent_log.append(rec)
            return rec
        url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
        resp = httpx.post(url, json={"chat_id": chat_id, "text": text}, timeout=5.0)
        rec = DeliveryRecord("telegram", chat_id, "sent" if resp.is_success else "failed", f"HTTP {resp.status_code}")
        self.sent_log.append(rec)
        return rec

    def send_web_push(self, subscription_id: str, payload: dict[str, Any]) -> DeliveryRecord:
        rec = DeliveryRecord("web_push", subscription_id, "queued_dry_run" if self.dry_run else "sent", payload.get("title", ""))
        self.sent_log.append(rec)
        return rec

    def send_email(self, to_addr: str, subject: str, body: str) -> DeliveryRecord:
        if self.dry_run or not self.smtp_host:
            rec = DeliveryRecord("email", to_addr, "queued_dry_run", subject)
            self.sent_log.append(rec)
            return rec
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.smtp_user or "advisory@neermattam.local"
        msg["To"] = to_addr
        msg.set_content(body)
        with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=5) as server:
            if self.smtp_user and self.smtp_pass:
                server.starttls()
                server.login(self.smtp_user, self.smtp_pass)
            server.send_message(msg)
        rec = DeliveryRecord("email", to_addr, "sent", subject)
        self.sent_log.append(rec)
        return rec

    def send_sms(self, phone_ref: str, text: str, opt_in: bool = False) -> DeliveryRecord:
        if not self.enable_sms or not opt_in:
            rec = DeliveryRecord("sms", phone_ref, "blocked_disabled_or_no_opt_in", "SMS adapter off by default")
            self.sent_log.append(rec)
            return rec
        rec = DeliveryRecord("sms", phone_ref, "queued_dry_run" if self.dry_run else "sent", text[:80])
        self.sent_log.append(rec)
        return rec

    def send_whatsapp(self, phone_ref: str, text: str, opt_in: bool = False) -> DeliveryRecord:
        if not self.enable_whatsapp or not opt_in:
            rec = DeliveryRecord("whatsapp", phone_ref, "blocked_disabled_or_no_opt_in", "WhatsApp adapter off by default")
            self.sent_log.append(rec)
            return rec
        rec = DeliveryRecord("whatsapp", phone_ref, "queued_dry_run" if self.dry_run else "sent", text[:80])
        self.sent_log.append(rec)
        return rec
