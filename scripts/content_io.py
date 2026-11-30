"""Shared reading of `content/`: episode folders, statuses, YAML, and frontmatter."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

FOLDER_RE = re.compile(r"^(\d{3,})([a-z])?$")
STATUS_VALUES = frozenset(
    {
        "draft",
        "transcript-reviewed",
        "readable-reviewed",
        "ready",
        "catalog",
    }
)
PUBLIC_STATUSES = frozenset({"ready", "catalog"})

_SHOWNOTES_SECTION = re.compile(
    r"^## Shownotes line[ \t]*\n(.*?)(?=^## |\Z)",
    re.M | re.S,
)
_MD_LINK = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
_YOUTUBE_ID_RES = (
    re.compile(r"[?&]v=([\w-]{6,})"),
    re.compile(r"youtu\.be/([\w-]{6,})"),
    re.compile(r"/embed/([\w-]{6,})"),
)


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def load_yaml(path: Path) -> dict[str, Any]:
    """Load a YAML mapping. Raises yaml.YAMLError or ValueError (not a mapping)."""
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: must be a mapping")
    return data


def load_person(path: Path) -> dict[str, Any]:
    """Return {"slug", "name", "links"} for `content/people/<slug>.md`; name is required."""
    if not path.is_file():
        raise ValueError(f"{path}: unknown person slug {path.stem!r}")
    data, _body = read_frontmatter(path)
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{path}: missing name")
    links_raw = data.get("links") or {}
    links: dict[str, str] = {}
    if isinstance(links_raw, dict):
        for key, url in links_raw.items():
            if isinstance(url, str) and url:
                links[str(key)] = url
    return {"slug": path.stem, "name": name.strip(), "links": links}


def load_people(content: Path) -> dict[str, dict[str, Any]]:
    """Every person under `content/people/`, keyed by slug."""
    return {path.stem: load_person(path) for path in sorted((content / "people").glob("*.md"))}


def parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, str, list[str]]:
    """Return (data, body, errors). data is None if frontmatter is missing/invalid."""
    if not text.startswith("---\n") and text != "---":
        return None, text, ["missing YAML frontmatter"]
    end = text.find("\n---\n", 4)
    if end == -1:
        if text.endswith("\n---"):
            raw = text[4:-4]
            body = ""
        else:
            return None, text, ["unterminated YAML frontmatter"]
    else:
        raw = text[4:end]
        body = text[end + 5 :]
    try:
        data = yaml.safe_load(raw) or {}
    except yaml.YAMLError as exc:
        return None, text, [f"invalid YAML frontmatter: {exc}"]
    if not isinstance(data, dict):
        return None, body, ["frontmatter must be a mapping"]
    return data, body, []


def read_frontmatter(path: Path) -> tuple[dict[str, Any], str]:
    """Return (data, body); a file without frontmatter gives ({}, text).

    Raises ValueError when frontmatter is present but broken.
    """
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    data, body, errors = parse_frontmatter(text)
    if data is None:
        raise ValueError(f"{path}: {errors[0]}")
    return data, body


def youtube_video_id(url: str) -> str | None:
    for pattern in _YOUTUBE_ID_RES:
        match = pattern.search(url)
        if match:
            return match.group(1)
    return None


def shownotes_link(body: str) -> str | None:
    match = _SHOWNOTES_SECTION.search(body)
    if not match:
        return None
    link = _MD_LINK.search(match.group(1))
    return link.group(1) if link else None
