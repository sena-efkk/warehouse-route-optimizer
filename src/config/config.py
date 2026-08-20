"""Configuration loading with deep-merge and env overrides.

All simulation parameters are defined in config/simulation.yaml (or an
alternative path passed to load_config). No magic numbers should live in
the code that are not configurable here.
"""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "simulation.yaml"


def deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge `override` into `base`."""
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


class Config:
    """Dict-like access with dotted path support and defaults."""

    def __init__(self, data: dict[str, Any], path: Path | None = None):
        self._data = data
        self.path = path

    def get(self, dotted_path: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted_path.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def __getitem__(self, dotted_path: str) -> Any:
        value = self.get(dotted_path)
        if value is None:
            raise KeyError(f"missing config key: {dotted_path}")
        return value

    def section(self, name: str) -> dict[str, Any]:
        value = self.get(name, {})
        if not isinstance(value, dict):
            raise TypeError(f"config section {name!r} is not a mapping")
        return value

    def with_overrides(self, overrides: dict[str, Any]) -> "Config":
        return Config(deep_merge(self._data, overrides), self.path)

    def to_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)


PATH_KEYS = [
    "paths.raw_dir",
    "paths.generated_dir",
    "paths.outputs_dir",
    "paths.warehouses_file",
    "routing.cache_db",
    "shipping.tariffs_file",
]


def _absolutize(data: dict, base: Path) -> dict:
    """Resolve relative data paths against the project root."""
    out = copy.deepcopy(data)
    for key in PATH_KEYS:
        node = out
        parts = key.split(".")
        for part in parts[:-1]:
            if not isinstance(node.get(part), dict):
                break
            node = node[part]
        else:
            value = node.get(parts[-1])
            if isinstance(value, str) and not Path(value).is_absolute():
                node[parts[-1]] = str((base / value).resolve())
    return out


def load_config(path: str | Path | None = None) -> Config:
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    data = _absolutize(data, path.parent.parent)
    if "GOOGLE_MAPS_API_KEY" in os.environ:
        data.setdefault("routing", {})["google_api_key_env"] = "GOOGLE_MAPS_API_KEY"
    return Config(data, path)
