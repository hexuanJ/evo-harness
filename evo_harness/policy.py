from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse


@dataclass
class Policy:
    workspace_root: Path
    http_allow_domains: set[str]
    max_steps: int = 12
    allow_output_write: bool = True
    allow_general_write: bool = False
    max_total_tokens: int | None = None
    max_total_cost: float | None = None
    cost_currency: str = "USD"
    max_context_chars: int = 80_000
    require_approval_for: set[str] = field(default_factory=set)

    def __post_init__(self):
        self.workspace_root = self.workspace_root.resolve()
        self.workspace_root.mkdir(parents=True, exist_ok=True)

    def resolve_inside_workspace(self, raw_path: str | Path) -> Path:
        p = Path(raw_path)
        if not p.is_absolute():
            p = self.workspace_root / p
        p = p.resolve()
        try:
            p.relative_to(self.workspace_root)
        except ValueError as exc:
            raise PermissionError(f"路径越界: {p}") from exc
        return p

    def check_read(self, raw_path: str | Path) -> Path:
        return self.resolve_inside_workspace(raw_path)

    def check_write(self, raw_path: str | Path) -> Path:
        p = self.resolve_inside_workspace(raw_path)

        if self.allow_general_write:
            return p

        try:
            p.relative_to(self.workspace_root / "output")
        except ValueError as exc:
            raise PermissionError(f"默认只允许写 output 目录: {p}") from exc

        if not self.allow_output_write:
            raise PermissionError(f"禁止写入: {p}")

        return p

    def check_http(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise PermissionError(f"只允许 http/https: {url}")

        host = parsed.hostname or ""
        if not host:
            raise PermissionError(f"无效 URL: {url}")

        for allowed in self.http_allow_domains:
            if host == allowed or host.endswith("." + allowed):
                return

        raise PermissionError(f"域名不在白名单: {host}")


def default_policy(workspace: Path) -> Policy:
    return Policy(
        workspace_root=workspace,
        http_allow_domains={
            "localhost",
            "127.0.0.1",
            "arxiv.org",
            "github.com",
            "raw.githubusercontent.com",
        },
        max_steps=12,
        allow_output_write=True,
        allow_general_write=False,
    )
