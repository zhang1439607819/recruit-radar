"""BaseSource abstraction and SourceRegistry."""

from __future__ import annotations

from abc import ABC, abstractmethod

import httpx

from app.pipeline.normalizer import RawJob

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


class BaseSource(ABC):
    """Interface every recruitment source adapter must implement."""

    name: str = "base"
    display_name: str = "Base Source"
    tier: str = "tier1"  # tier1 | tier2
    default_category: str = "央国企"
    enabled_by_default: bool = True
    require_positive_keyword: bool = False

    @abstractmethod
    async def fetch(self, client: httpx.AsyncClient) -> list[RawJob]:
        """Fetch raw job items from the upstream public endpoint."""


class SourceRegistry:
    """In-memory registry of all configured source adapters."""

    def __init__(self) -> None:
        self._sources: dict[str, BaseSource] = {}

    def register(self, source: BaseSource) -> None:
        self._sources[source.name] = source

    def get(self, name: str) -> BaseSource | None:
        return self._sources.get(name)

    def all(self) -> list[BaseSource]:
        return list(self._sources.values())

    def names(self) -> list[str]:
        return list(self._sources.keys())
