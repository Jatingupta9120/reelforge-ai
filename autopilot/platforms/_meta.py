"""Shared Meta Graph API pieces (Instagram, Facebook, Threads)."""
from __future__ import annotations

from ._common import poll


def graph(config) -> str:
    return f"https://graph.facebook.com/{config.get('publishing.meta_graph_version', 'v21.0')}"


def wait_container(http, base: str, container_id: str, token: str, field: str = "status_code") -> None:
    def status() -> str:
        return http.get(f"{base}/{container_id}", params={"fields": field, "access_token": token}).json().get(field, "")
    poll(status, done={"FINISHED", "PUBLISHED"}, failed={"ERROR", "EXPIRED"})
