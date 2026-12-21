"""Small plugin, tool and adapter registries inspired by DeepSeek Harness.

Studio does not depend on Cordis or on DeepSeek Harness code. It adopts the
useful architectural idea that every capability (model adapter, tool, registry,
event store, workflow engine) is a replaceable registered plugin with explicit
metadata instead of hard-coded coupling. See docs/DEEPSEEK_HARNESS_ADAPTATION.md.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class PluginEntry:
    kind: str
    name: str
    description: str
    capabilities: dict[str, Any] = field(default_factory=dict)
    implementation: Any = None
    builtin: bool = True


class PluginRegistry:
    def __init__(self) -> None:
        self._plugins: dict[tuple[str, str], PluginEntry] = {}

    def register(self, kind: str, name: str, implementation: Any, description: str, capabilities: dict[str, Any] | None = None) -> None:
        key = (kind.strip().lower(), name.strip())
        self._plugins[key] = PluginEntry(
            kind=key[0],
            name=key[1],
            description=description,
            capabilities=dict(capabilities or {}),
            implementation=implementation,
        )

    def get(self, kind: str, name: str) -> PluginEntry | None:
        return self._plugins.get((kind.strip().lower(), name.strip()))

    def by_kind(self, kind: str) -> list[PluginEntry]:
        return [entry for entry in self._plugins.values() if entry.kind == kind.lower()]

    def list(self) -> list[dict[str, Any]]:
        return [
            {
                "kind": entry.kind,
                "name": entry.name,
                "description": entry.description,
                "capabilities": entry.capabilities,
                "builtin": entry.builtin,
            }
            for entry in sorted(self._plugins.values(), key=lambda item: (item.kind, item.name))
        ]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, dict[str, Any]] = {}

    def register(self, name: str, handler: Callable[..., Any], description: str, *, category: str = "core", input_schema: dict[str, Any] | None = None) -> None:
        self._tools[name] = {
            "name": name,
            "description": description,
            "category": category,
            "input_schema": input_schema or {"type": "object", "additionalProperties": True},
            "handler": handler,
        }

    def names(self) -> list[str]:
        return sorted(self._tools)

    def get(self, name: str) -> dict[str, Any] | None:
        return self._tools.get(name)

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        entry = self._tools.get(name)
        if entry is None:
            raise KeyError(f"Unknown tool: {name}")
        return entry["handler"](**(arguments or {}))

    def list(self) -> list[dict[str, Any]]:
        return [
            {key: value for key, value in entry.items() if key != "handler"}
            for _, entry in sorted(self._tools.items())
        ]
