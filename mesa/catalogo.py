"""Modelos que o Claude e o Codex deste computador já conhecem."""

from __future__ import annotations

import json
from pathlib import Path

HOME = Path.home()

CLAUDE_FALLBACK = [
    {"id": "claude-haiku-5-5", "name": "Haiku 5.5"},
    {"id": "claude-sonnet-5-5", "name": "Sonnet 5.5"},
    {"id": "claude-opus-5-5", "name": "Opus 5.5"},
    {"id": "claude-fable-5-1", "name": "Fable 5.1"},
]
CODEX_FALLBACK = [
    {"id": "gpt-6-astra", "name": "GPT-6-Astra"},
    {"id": "gpt-6.1-sol", "name": "GPT-6.1-Sol"},
    {"id": "gpt-6-sol", "name": "GPT-6-Sol"},
    {"id": "gpt-6-luna", "name": "GPT-6-Luna"},
]
CURSOR_MODELS = [{"id": "grok-4.7", "name": "Grok 4.7 · este chat"}]


def list_models() -> dict:
    return {
        "cursor": CURSOR_MODELS,
        "claude": _claude(),
        "codex": _codex(),
    }


def _claude() -> list[dict]:
    folder = HOME / ".claude" / "cache" / "model-catalog"
    if not folder.is_dir():
        return CLAUDE_FALLBACK
    candidates = sorted(folder.glob("*-cc.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in candidates:
        models = _read_claude(path)
        if models:
            return models
    return CLAUDE_FALLBACK


def _read_claude(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    catalog = data.get("catalog") or {}
    if catalog.get("surface") not in {None, "cc"}:
        return []
    raw = ((catalog.get("config") or {}).get("models")) or []
    main = []
    extra = []
    for item in raw:
        model_id = str(item.get("id") or "").strip()
        name = str(item.get("name") or model_id).strip()
        if not model_id:
            continue
        bucket = main if item.get("section") == "main" else extra
        bucket.append({"id": model_id, "name": name})
    return main + extra


def _codex() -> list[dict]:
    path = HOME / ".codex" / "models_cache.json"
    if not path.is_file():
        return CODEX_FALLBACK
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return CODEX_FALLBACK
    found = []
    for item in data.get("models") or []:
        if item.get("visibility") != "list":
            continue
        slug = str(item.get("slug") or "").strip()
        name = str(item.get("display_name") or slug).strip()
        if slug:
            found.append({"id": slug, "name": name})
    return found or CODEX_FALLBACK
