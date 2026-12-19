"""WeChat push adapters: Server酱, WxPusher, PushPlus, and dry-run Noop."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

from app.config import Settings


@dataclass
class PushResult:
    ok: bool
    channel: str
    error: str = ""


class BaseNotifier(ABC):
    channel_name: str = "none"

    @abstractmethod
    async def send(self, title: str, markdown_body: str) -> PushResult:
        """Send a push notification."""


class NoopNotifier(BaseNotifier):
    """Records digest locally without hitting external push APIs."""

    channel_name = "none"

    async def send(self, title: str, markdown_body: str) -> PushResult:
        return PushResult(ok=True, channel=self.channel_name, error="")


class ServerChanNotifier(BaseNotifier):
    channel_name = "serverchan"

    def __init__(self, sendkey: str) -> None:
        self.sendkey = sendkey.strip()

    async def send(self, title: str, markdown_body: str) -> PushResult:
        if not self.sendkey:
            return PushResult(ok=False, channel=self.channel_name, error="未配置 SERVERCHAN_SENDKEY")
        url = f"https://sctapi.ftqq.com/{self.sendkey}.send"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, data={"title": title[:64], "desp": markdown_body})
                resp.raise_for_status()
                body = resp.json()
                if body.get("code") == 0:
                    return PushResult(ok=True, channel=self.channel_name)
                return PushResult(
                    ok=False,
                    channel=self.channel_name,
                    error=str(body.get("message") or body),
                )
        except Exception as exc:
            return PushResult(ok=False, channel=self.channel_name, error=str(exc))


class WxPusherNotifier(BaseNotifier):
    channel_name = "wxpusher"

    def __init__(self, app_token: str, uids: list[str]) -> None:
        self.app_token = app_token.strip()
        self.uids = [u.strip() for u in uids if u.strip()]

    async def send(self, title: str, markdown_body: str) -> PushResult:
        if not self.app_token or not self.uids:
            return PushResult(
                ok=False,
                channel=self.channel_name,
                error="未配置 WXPUSHER_APP_TOKEN 或 WXPUSHER_UIDS",
            )
        url = "https://wxpusher.zjiecode.com/api/send/message"
        payload = {
            "appToken": self.app_token,
            "content": markdown_body,
            "summary": title[:96],
            "contentType": 3,  # Markdown
            "uids": self.uids,
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                body = resp.json()
                if body.get("code") == 1000:
                    return PushResult(ok=True, channel=self.channel_name)
                return PushResult(
                    ok=False,
                    channel=self.channel_name,
                    error=str(body.get("msg") or body),
                )
        except Exception as exc:
            return PushResult(ok=False, channel=self.channel_name, error=str(exc))


class PushPlusNotifier(BaseNotifier):
    channel_name = "pushplus"

    def __init__(self, token: str) -> None:
        self.token = token.strip()

    async def send(self, title: str, markdown_body: str) -> PushResult:
        if not self.token:
            return PushResult(ok=False, channel=self.channel_name, error="未配置 PUSHPLUS_TOKEN")
        url = "https://www.pushplus.plus/send"
        payload = {
            "token": self.token,
            "title": title[:80],
            "content": markdown_body,
            "template": "markdown",
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                body = resp.json()
                if body.get("code") == 200:
                    return PushResult(ok=True, channel=self.channel_name)
                return PushResult(
                    ok=False,
                    channel=self.channel_name,
                    error=str(body.get("msg") or body),
                )
        except Exception as exc:
            return PushResult(ok=False, channel=self.channel_name, error=str(exc))


def build_notifier(cfg: Settings) -> BaseNotifier:
    channel = (cfg.push_channel or "none").strip().lower()
    if channel == "serverchan":
        return ServerChanNotifier(cfg.serverchan_sendkey)
    if channel == "wxpusher":
        uids = [u.strip() for u in cfg.wxpusher_uids.split(",") if u.strip()]
        return WxPusherNotifier(cfg.wxpusher_app_token, uids)
    if channel == "pushplus":
        return PushPlusNotifier(cfg.pushplus_token)
    return NoopNotifier()
