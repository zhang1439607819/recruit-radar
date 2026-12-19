"""Application settings and YAML rule loader."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Environment-backed runtime configuration."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_host: str = "0.0.0.0"
    app_port: int = 8000
    account_mode: bool = True
    app_timezone: str = "Asia/Shanghai"
    database_path: str = str(PROJECT_ROOT / "data" / "recruit.db")
    rules_path: str = str(PROJECT_ROOT / "rules" / "rules.yaml")

    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""

    # V1.6 可选中文 Embedding 模型：auto | bge | openai | local
    # auto 模式优先使用本机已安装的 BGE 模型，未安装时自动回退至离线语义编码器（不产生费用）
    embedding_provider: str = "auto"
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    embedding_base_url: str = ""
    embedding_api_key: str = ""

    scheduler_enabled: bool = True
    watch_interval_minutes: int = 60
    digest_times: str = "08:00,20:00"
    source_alert_threshold: int = 3

    push_channel: str = "none"  # none | serverchan | wxpusher | pushplus
    serverchan_sendkey: str = ""
    wxpusher_app_token: str = ""
    wxpusher_uids: str = ""
    pushplus_token: str = ""

    gugu_api_appid: str = ""
    gugu_api_appkey: str = ""

    request_delay_seconds: float = 1.5
    request_timeout_seconds: float = 15.0

    def resolved_db_path(self) -> Path:
        p = Path(self.database_path)
        return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()

    def resolved_rules_path(self) -> Path:
        p = Path(self.rules_path)
        return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()

    def parsed_digest_times(self) -> list[tuple[int, int]]:
        results: list[tuple[int, int]] = []
        for raw in self.digest_times.split(","):
            raw = raw.strip()
            if not raw or ":" not in raw:
                continue
            hh_str, mm_str = raw.split(":", 1)
            try:
                hh, mm = int(hh_str), int(mm_str)
                if 0 <= hh <= 23 and 0 <= mm <= 59:
                    results.append((hh, mm))
            except ValueError:
                continue
        return results or [(8, 0), (20, 0)]


@dataclass
class FilterRules:
    """User-editable rules loaded from rules/rules.yaml."""

    preferred_locations: list[str] = field(default_factory=list)
    preferred_categories: list[str] = field(default_factory=list)
    positive_keywords: list[str] = field(default_factory=list)
    negative_keywords: list[str] = field(default_factory=list)
    cs_keywords: list[str] = field(default_factory=list)
    search_keywords: list[str] = field(default_factory=list)
    category_rules: dict[str, list[str]] = field(default_factory=dict)
    provincial_hr_sources: list[dict[str, Any]] = field(default_factory=list)
    rss_sources: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "FilterRules":
        if not path.exists():
            return cls()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls(
            preferred_locations=list(data.get("preferred_locations") or []),
            preferred_categories=list(data.get("preferred_categories") or []),
            positive_keywords=list(data.get("positive_keywords") or []),
            negative_keywords=list(data.get("negative_keywords") or []),
            cs_keywords=list(data.get("cs_keywords") or []),
            search_keywords=list(data.get("search_keywords") or []),
            category_rules=dict(data.get("category_rules") or {}),
            provincial_hr_sources=list(data.get("provincial_hr_sources") or []),
            rss_sources=list(data.get("rss_sources") or []),
        )

    def save(self, path: Path) -> None:
        payload = {
            "preferred_locations": self.preferred_locations,
            "preferred_categories": self.preferred_categories,
            "positive_keywords": self.positive_keywords,
            "negative_keywords": self.negative_keywords,
            "cs_keywords": self.cs_keywords,
            "search_keywords": self.search_keywords,
            "category_rules": self.category_rules,
            "provincial_hr_sources": self.provincial_hr_sources,
            "rss_sources": self.rss_sources,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )


settings = Settings()
