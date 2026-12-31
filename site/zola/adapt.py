#!/usr/bin/env python3
"""Thin adapter: project content/ into a Zola tree, then build."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import markdown
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from check_content import Checker  # noqa: E402
from content_io import (  # noqa: E402
    FOLDER_RE,
    PUBLIC_STATUSES,
    load_person,
    load_yaml,
    read_frontmatter,
    repo_root,
    shownotes_link,
    youtube_video_id,
)

OLD_HOME_PAGE_SIZE = 8
START_FILE = "start.yml"

def _libsyn_embed(episode_id: int) -> str:
    return (
        f"https://html5-player.libsyn.com/embed/episode/id/{episode_id}/"
        "height/100/width//thumbnail/no/render-playlist/no/"
        "theme/custom/tdest_id/1041254/custom-color/5a51ea"
    )


def youtube_embed(watch_url: Any) -> str:
    if not isinstance(watch_url, str) or not watch_url:
        return ""
    video_id = youtube_video_id(watch_url)
    if video_id is None:
        raise SystemExit(f"youtube_url has no video ID: {watch_url}")
    return f"https://www.youtube-nocookie.com/embed/{video_id}"

STATIC_PAGES: tuple[tuple[str, str], ...] = (
    ("about", "about.md"),
    ("chat", "chat.md"),
    ("donate", "donate.md"),
    ("for-sponsors", "for-sponsors.md"),
    ("best-of-2020", "best-of-2020.md"),
    ("bb-bonus-rms", "bb-bonus-rms.md"),
    ("ep100an", "ep100an.md"),
)


def stack_dir() -> Path:
    return Path(__file__).resolve().parent


def site_root() -> Path:
    return stack_dir().parent


def heading_title(path: Path, text: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    raise SystemExit(f"{path}: missing '# ' heading")


def md_to_html(text: str) -> str:
    return markdown.markdown(
        text,
        extensions=["extra", "sane_lists"],
        output_format="html",
    )


def format_date(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def display_date(meta: dict[str, Any]) -> str | None:
    return format_date(meta.get("publication_date"))


def dump_frontmatter(data: dict[str, Any]) -> str:
    return yaml.safe_dump(
        data,
        allow_unicode=True,
        default_flow_style=False,
        sort_keys=False,
    ).rstrip() + "\n"


def dark_logo(src: Path) -> Path | None:
    """Sibling mark for a dark page: `name-dark.ext` beside `name.ext`."""
    variant = src.with_name(f"{src.stem}-dark{src.suffix}")
    if variant.is_file():
        return variant
    return None


def active_sponsor_logos(content: Path, latest: int) -> tuple[list[dict[str, str]], list[tuple[Path, str]]]:
    """Sponsors whose paid range includes the latest published episode."""
    sp_dir = content / "sponsorships"
    sponsors: list[dict[str, str]] = []
    copies: list[tuple[Path, str]] = []
    if not sp_dir.is_dir():
        return sponsors, copies
    for path in sorted(sp_dir.glob("*.md")):
        if path.name == "sponsorship-template.md":
            continue
        data, body = read_frontmatter(path)
        org = data.get("organization")
        first = data.get("first_episode")
        last = data.get("last_episode")
        logo = data.get("logo")
        if not isinstance(org, str) or not isinstance(first, int) or not isinstance(last, int):
            continue
        if not (first <= latest <= last):
            continue
        if not isinstance(logo, str) or not logo.strip():
            raise SystemExit(f"{path}: active sponsorship is missing logo")
        src = sp_dir / logo
        if not src.is_file():
            raise SystemExit(f"{path}: missing logo file {logo}")
        url = shownotes_link(body)
        if url is None:
            raise SystemExit(f"{path}: Shownotes line needs one markdown link")
        name = load_yaml(content / "organizations" / f"{org}.yml")["name"]
        public_logo = f"sponsors/{src.name}"
        entry = {"name": name, "url": url, "logo": public_logo, "logo_dark": ""}
        copies.append((src, public_logo))
        dark = dark_logo(src)
        if dark is not None:
            entry["logo_dark"] = f"sponsors/{dark.name}"
            copies.append((dark, entry["logo_dark"]))
        sponsors.append(entry)
    sponsors.sort(key=lambda item: item["name"].casefold())
    return sponsors, copies


def project_articles(
    content: Path, content_out: Path, data_pages: Path
) -> list[tuple[Path, str]]:
    """Publish content/articles as /articles/ and one page per article."""
    root = content / "articles"
    copies: list[tuple[Path, str]] = []
    index_path = root / "index.md"
    if not index_path.is_file():
        return copies
    text = index_path.read_text(encoding="utf-8").strip()
    title = heading_title(index_path, text)
    html_name = "articles.html"
    (data_pages / html_name).write_text(md_to_html(text), encoding="utf-8")
    write_md(
        content_out / "articles" / "_index.md",
        {
            "title": title,
            "template": "static.html",
            "extra": {"html_file": html_name},
        },
    )
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        article = folder / "article.md"
        if not article.is_file():
            raise SystemExit(f"{folder}: missing article.md")
        body = article.read_text(encoding="utf-8").strip()
        article_title = heading_title(article, body)
        html_name = f"article-{folder.name}.html"
        (data_pages / html_name).write_text(md_to_html(body), encoding="utf-8")
        write_md(
            content_out / "articles" / folder.name / "_index.md",
            {
                "title": article_title,
                "template": "static.html",
                "extra": {"html_file": html_name},
            },
        )
        for kind in ("images", "files"):
            folder_files = folder / kind
            if not folder_files.is_dir():
                continue
            for item in folder_files.iterdir():
                if item.suffix == ".txt" or not item.is_file():
                    continue
                copies.append((item, f"articles/{folder.name}/{kind}/{item.name}"))
    return copies


def write_md(path: Path, frontmatter: dict[str, Any], body: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = f"---\n{dump_frontmatter(frontmatter)}---\n"
    if body:
        text += body
        if not body.endswith("\n"):
            text += "\n"
    path.write_text(text, encoding="utf-8")


def local_page_assets(pages_dir: Path, page_dir: str, text: str) -> list[tuple[Path, str]]:
    copies: list[tuple[Path, str]] = []
    root = pages_dir.resolve()
    for match in re.finditer(r"!\[[^\]]*\]\(([^)\s]+)\)", text):
        rel = match.group(1)
        if "://" in rel or rel.startswith("/"):
            continue
        asset = (pages_dir / rel).resolve()
        try:
            asset.relative_to(root)
        except ValueError:
            raise SystemExit(
                f"content/pages/{page_dir}.md: image escapes content/pages: {rel}"
            )
        if not asset.is_file():
            raise SystemExit(f"content/pages/{page_dir}.md: missing image {rel}")
        copies.append((asset, f"{page_dir}/{rel}"))
    return copies


def project(root: Path, build: Path) -> tuple[list[dict[str, Any]], list[tuple[Path, str]]]:
    content = root / "content"
    pages_dir = content / "pages"
    zola = stack_dir()

    if build.exists():
        shutil.rmtree(build)
    build.mkdir(parents=True)

    shutil.copy2(zola / "config.toml", build / "config.toml")
    shutil.copytree(zola / "templates", build / "templates")

    content_out = build / "content"
    data_episodes = build / "data" / "episodes"
    data_pages = build / "data" / "pages"
    data_episodes.mkdir(parents=True)
    data_pages.mkdir(parents=True)

    write_md(
        content_out / "_index.md",
        {
            "title": "Базовый Блок",
            "template": "index.html",
        },
    )

    people: dict[str, dict[str, Any]] = {}
    episodes_meta: list[dict[str, Any]] = []
    image_copies: list[tuple[Path, str]] = []

    def resolve(items: Any) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        if not isinstance(items, list):
            return out
        for item in items:
            if not isinstance(item, dict):
                continue
            person_slug = item.get("slug")
            if not isinstance(person_slug, str):
                continue
            if person_slug not in people:
                people[person_slug] = load_person(content / "people" / f"{person_slug}.md")
                people[person_slug]["episodes"] = []
                people[person_slug]["is_guest"] = False
                people[person_slug]["guest_episodes"] = []
            out.append({"slug": person_slug, "name": people[person_slug]["name"]})
        return out

    included: list[tuple[Path, dict[str, Any], int, str]] = []
    episodes_dir = content / "episodes"
    for folder in episodes_dir.iterdir():
        folder_match = FOLDER_RE.match(folder.name)
        if not folder.is_dir() or folder_match is None:
            continue
        meta_path = folder / f"{folder.name}-episode.yml"
        if not meta_path.is_file():
            continue
        meta = load_yaml(meta_path)
        if meta.get("status") not in PUBLIC_STATUSES:
            continue
        number = int(folder_match.group(1))
        public_slug = f"e{folder.name}"
        included.append((folder, meta, number, public_slug))

    def sort_date(row: tuple[Path, dict[str, Any], int, str]) -> str:
        _folder, meta, _number, _slug = row
        return format_date(meta.get("publication_date")) or ""

    included.sort(key=lambda row: (sort_date(row), row[3]), reverse=True)

    for weight, (folder, meta, number, public_slug) in enumerate(included, start=1):
        hosts = resolve(meta.get("hosts"))
        guests = resolve(meta.get("guests"))

        for ref in hosts:
            people[ref["slug"]]["episodes"].append(
                {
                    "number": number,
                    "slug": public_slug,
                    "title": str(meta["title"]),
                    "role": "ведущий",
                }
            )
        for ref in guests:
            people[ref["slug"]]["is_guest"] = True
            people[ref["slug"]]["guest_episodes"].append(number)
            people[ref["slug"]]["episodes"].append(
                {
                    "number": number,
                    "slug": public_slug,
                    "title": str(meta["title"]),
                    "role": "гость",
                }
            )

        seen: set[str] = set()
        people_order: list[dict[str, str]] = []
        for ref in hosts + guests:
            if ref["slug"] not in seen:
                seen.add(ref["slug"])
                people_order.append(ref)

        shownotes = (folder / f"{folder.name}-shownotes.md").read_text(encoding="utf-8")
        shownotes_html = md_to_html(shownotes.strip())
        (data_episodes / f"{public_slug}-shownotes.html").write_text(
            shownotes_html,
            encoding="utf-8",
        )

        readable_path = folder / f"{folder.name}-readable.md"
        if readable_path.is_file():
            _fm, readable_body = read_frontmatter(readable_path)
            (data_episodes / f"{public_slug}-readable.html").write_text(
                md_to_html(readable_body.strip()),
                encoding="utf-8",
            )

        images = folder / "images"
        if images.is_dir():
            for img in images.iterdir():
                if img.suffix == ".txt" or not img.is_file():
                    continue
                image_copies.append((img, f"{public_slug}/images/{img.name}"))

        item_id = meta.get("libsyn_item_id")
        libsyn = _libsyn_embed(item_id) if isinstance(item_id, int) else ""
        audio_url = meta.get("audio_url") if isinstance(meta.get("audio_url"), str) else ""
        audio_bytes = meta.get("audio_bytes") if isinstance(meta.get("audio_bytes"), int) else 0
        ep_date = display_date(meta)
        ep_excerpt = excerpt(shownotes_html)
        frontmatter: dict[str, Any] = {
            "title": str(meta["title"]),
            "template": "episode.html",
            "weight": weight,
            "extra": {
                "number": number,
                "slug": public_slug,
                "hosts": hosts,
                "guests": guests,
                "people": people_order,
                "youtube_embed": youtube_embed(meta.get("youtube_url")),
                "libsyn_embed": libsyn,
                "description": ep_excerpt,
            },
        }
        if ep_date:
            frontmatter["extra"]["display_date"] = ep_date

        write_md(content_out / f"{public_slug}.md", frontmatter)
        card_meta: dict[str, Any] = {
            "number": number,
            "slug": public_slug,
            "title": str(meta["title"]),
            "date": sort_date((folder, meta, number, public_slug)),
            "excerpt": ep_excerpt,
            "homepage_excerpt": homepage_excerpt(shownotes),
            "audio_url": audio_url,
            "audio_bytes": audio_bytes,
            "hosts": hosts,
            "guests": guests,
            "has_readable": readable_path.is_file(),
        }
        if ep_date:
            card_meta["display_date"] = ep_date
        episodes_meta.append(card_meta)

    write_md(
        content_out / "people" / "_index.md",
        {"title": "People", "render": False},
    )

    for slug, person in sorted(people.items(), key=lambda item: item[0]):
        person_extra: dict[str, Any] = {
            "slug": slug,
            "is_guest": bool(person["is_guest"]),
            "episodes": person["episodes"],
            "guest_episodes": person["guest_episodes"],
        }
        if person["links"]:
            person_extra["links"] = person["links"]
        write_md(
            content_out / "people" / f"{slug}.md",
            {
                "title": person["name"],
                "template": "person.html",
                "extra": person_extra,
            },
        )

    write_md(
        content_out / "all-episodes" / "_index.md",
        {
            "title": "Все выпуски",
            "template": "all-episodes.html",
            "extra": {
                "episodes": [episode_card(ep) for ep in episodes_meta],
            },
        },
    )

    start = load_start_list(content, {ep["slug"]: ep for ep in episodes_meta})
    homepage_extra: dict[str, Any] = {
        "start": start,
    }
    if episodes_meta:
        homepage_extra["latest"] = episode_card(episodes_meta[0])
    write_md(
        content_out / "_index.md",
        {
            "title": "Базовый Блок",
            "template": "index.html",
            "extra": homepage_extra,
        },
    )

    guests_list = [
        {
            "slug": p["slug"],
            "name": p["name"],
            "guest_episodes": [
                {"number": e["number"], "slug": e["slug"], "title": e["title"]}
                for e in p["episodes"]
                if e["role"] == "гость"
            ],
            "host_episodes": [
                {"number": e["number"], "slug": e["slug"], "title": e["title"]}
                for e in p["episodes"]
                if e["role"] == "ведущий"
            ],
        }
        for p in sorted(people.values(), key=lambda x: x["name"])
        if p["is_guest"]
    ]
    guests_by_last = sorted(guests_list, key=lambda p: p["name"].split()[-1])
    write_md(
        content_out / "guests" / "_index.md",
        {
            "title": "Гости",
            "template": "guests.html",
            "extra": {"guests": guests_list, "sort_mode": "first"},
        },
    )
    write_md(
        content_out / "guests" / "by-last-name" / "_index.md",
        {
            "title": "Гости",
            "template": "guests.html",
            "extra": {"guests": guests_by_last, "sort_mode": "last"},
        },
    )

    page_copies: list[tuple[Path, str]] = []
    for page_dir, filename in STATIC_PAGES:
        text = (pages_dir / filename).read_text(encoding="utf-8").strip()
        title = heading_title(pages_dir / filename, text)
        html_name = f"{page_dir}.html"
        (data_pages / html_name).write_text(md_to_html(text), encoding="utf-8")
        write_md(
            content_out / page_dir / "_index.md",
            {
                "title": title,
                "template": "static.html",
                "extra": {"html_file": html_name},
            },
        )
        page_copies.extend(local_page_assets(pages_dir, page_dir, text))

    latest = max((ep["number"] for ep in episodes_meta), default=None)
    if latest is None:
        sponsors, logo_copies = [], []
    else:
        sponsors, logo_copies = active_sponsor_logos(content, latest)
    (build / "data" / "sidebar.json").write_text(
        json.dumps({"sponsors": sponsors}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    article_copies = project_articles(content, content_out, data_pages)
    print(
        f"Projected {len(episodes_meta)} episodes, {len(people)} people, "
        f"{len(sponsors)} sponsor logos (latest episode {latest}) → {build}"
    )
    return episodes_meta, logo_copies + article_copies + image_copies + page_copies


SITE_URL = "https://basicblockradio.com"


def plain_text(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", text).strip()


def excerpt(html: str, limit: int = 300) -> str:
    text = plain_text(html)
    if len(text) > limit:
        cut = text[:limit].rsplit(" ", 1)[0]
        return cut + "…"
    return text


def shownotes_body(shownotes: str) -> str:
    lines = shownotes.strip().splitlines()
    if not lines:
        return ""
    return "\n".join(lines[1:]).strip()


def first_paragraph(text: str) -> str:
    body = text.strip()
    if not body:
        return ""
    if body.lstrip().startswith("<"):
        match = re.search(r"<p\b[^>]*>(.*?)</p>", body, flags=re.I | re.S)
        chunk = match.group(1) if match else body
        return plain_text(chunk)
    chunk = re.split(r"\n\s*\n", body, maxsplit=1)[0]
    return plain_text(md_to_html(chunk))


def homepage_excerpt(shownotes: str) -> str:
    return first_paragraph(shownotes_body(shownotes))


def episode_card(ep: dict[str, Any]) -> dict[str, Any]:
    card = {
        "slug": ep["slug"],
        "title": ep["title"],
        "hosts": ep["hosts"],
        "guests": ep["guests"],
        "has_readable": ep["has_readable"],
    }
    if ep.get("display_date"):
        card["display_date"] = ep["display_date"]
    if ep.get("homepage_excerpt"):
        card["excerpt"] = ep["homepage_excerpt"]
    return card


def load_start_list(content: Path, episodes_by_slug: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    path = content / START_FILE
    if not path.is_file():
        raise SystemExit(f"missing {path.relative_to(content.parent)}")
    data = load_yaml(path)
    items = data.get("episodes") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise SystemExit(f"{path}: episodes must be a non-empty list")
    start: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise SystemExit(f"{path}: episodes[{index}] must be a mapping")
        slug = item.get("slug")
        if not isinstance(slug, str) or not slug:
            raise SystemExit(f"{path}: episodes[{index}] needs slug")
        if slug in seen:
            raise SystemExit(f"{path}: duplicate slug {slug}")
        seen.add(slug)
        episode = episodes_by_slug.get(slug)
        if episode is None:
            raise SystemExit(f"{path}: unknown or unpublished episode {slug}")
        start.append(episode_card(episode))
    return start


def rfc2822(day: str) -> str:
    dt = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return format_datetime(dt)


def write_rss(out: Path, episodes: list[dict[str, Any]]) -> None:
    import xml.sax.saxutils as sax

    items = []
    for ep in sorted(episodes, key=lambda e: e["date"], reverse=True):
        audio_url = ep.get("audio_url") or ""
        audio_len = ep.get("audio_bytes") or 0
        if not audio_url or not audio_len:
            continue
        items.append(
            "  <item>\n"
            f"    <title>{sax.escape(ep['title'])}</title>\n"
            f"    <link>{SITE_URL}/{ep['slug']}/</link>\n"
            f"    <guid isPermaLink=\"false\">bbr-{ep['slug']}</guid>\n"
            f"    <pubDate>{rfc2822(ep['date'])}</pubDate>\n"
            f"    <description>{sax.escape(ep['excerpt'])}</description>\n"
            "    <enclosure"
            f" url=\"{sax.escape(audio_url)}\""
            f" length=\"{audio_len}\" type=\"audio/mpeg\" />\n"
            "  </item>"
        )
    rss = (
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"
        "<rss version=\"2.0\">\n"
        "<channel>\n"
        "  <title>Базовый Блок — подкаст про блокчейн</title>\n"
        f"  <link>{SITE_URL}/</link>\n"
        "  <description>Архив выпусков подкаста «Базовый Блок» с полными текстами и расшифровками.</description>\n"
        "  <language>ru</language>\n" + "\n".join(items) + "\n</channel>\n</rss>\n"
    )
    (out / "rss.xml").write_text(rss, encoding="utf-8")


def write_sitemap(out: Path) -> None:
    import xml.sax.saxutils as sax

    urls = []
    for index in sorted(out.rglob("index.html")):
        rel = index.parent.relative_to(out).as_posix()
        loc = SITE_URL + ("/" if rel == "." else f"/{rel}/")
        urls.append(f"  <url><loc>{sax.escape(loc)}</loc></url>")
    sm = (
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"
        "<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">\n"
        + "\n".join(urls)
        + "\n</urlset>\n"
    )
    (out / "sitemap.xml").write_text(sm, encoding="utf-8")


def write_robots(out: Path) -> None:
    (out / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n",
        encoding="utf-8",
    )


# Old WordPress paths that point at an episode already in this build.
REDIRECTS: tuple[tuple[str, str, str], ...] = (
    ("for-sponsors-and-advertisers", "for-sponsors/index.html", "/for-sponsors/"),
    ("ep212", "e212/index.html", "/e212/"),
    ("ep099", "e099/index.html", "/e099/"),
    ("https-basicblockradio-com-e214", "e214/index.html", "/e214/"),
    ("https-basicblockradio-com-e215", "e215/index.html", "/e215/"),
    ("best-of-basic-block-1", "best-of-2020/index.html", "/best-of-2020/"),
    (
        "базовый-блок-лучшее-часть-2-из-4",
        "best-of-2020/index.html",
        "/best-of-2020/",
    ),
    (
        "базовый-блок-лучшее-часть-3-из-4",
        "best-of-2020/index.html",
        "/best-of-2020/",
    ),
    ("flash-attacks", "articles/flash-attacks/index.html", "/articles/flash-attacks/"),
    (
        "51-percent-attack",
        "articles/51-percent-attack/index.html",
        "/articles/51-percent-attack/",
    ),
    (
        "bitcoin-reformation",
        "articles/bitcoin-reformation/index.html",
        "/articles/bitcoin-reformation/",
    ),
)


def notice_page(title: str, message: str, home_href: str, css_href: str, logo_href: str) -> str:
    logo_dark_href = logo_href.removesuffix(".png") + "-dark.png"
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ru">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "  <script>\n"
        "    try {\n"
        '      if (localStorage.getItem("theme") === "dark") {\n'
        '        document.documentElement.setAttribute("data-theme", "dark");\n'
        "      }\n"
        "    } catch (e) {}\n"
        "  </script>\n"
        f"  <title>{title}</title>\n"
        '  <meta name="robots" content="noindex">\n'
        f'  <link rel="stylesheet" href="{css_href}">\n'
        "</head>\n"
        "<body>\n"
        '  <div class="wrap">\n'
        '    <header class="site">\n'
        f'      <h1><a href="{home_href}"><img class="logo for-light" src="{logo_href}" alt="Базовый Блок" width="240" height="52"><img class="logo for-dark" src="{logo_dark_href}" alt="Базовый Блок" width="240" height="52"></a></h1>\n'
        "    </header>\n"
        "    <main>\n"
        f"      <p>{message}</p>\n"
        f'      <p><a href="{home_href}">На главную</a></p>\n'
        "    </main>\n"
        "  </div>\n"
        "</body>\n"
        "</html>\n"
    )


def redirect_page(target: str) -> str:
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ru">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'  <meta http-equiv="refresh" content="0; url={target}">\n'
        f'  <link rel="canonical" href="{target}">\n'
        "  <title>Базовый Блок</title>\n"
        '  <meta name="robots" content="noindex">\n'
        "</head>\n"
        "<body>\n"
        f'  <p><a href="{target}">Дальше</a></p>\n'
        "</body>\n"
        "</html>\n"
    )


def write_old_home_pagers(out: Path, episode_count: int) -> list[str]:
    """Old homepage pagers now live on the catalog."""
    rules: list[str] = []
    page1 = out / "page" / "1"
    page1.mkdir(parents=True, exist_ok=True)
    (page1 / "index.html").write_text(redirect_page("../../index.html"), encoding="utf-8")
    rules.append("/page/1 / 301")
    rules.append("/page/1/ / 301")
    last = max(2, (episode_count + OLD_HOME_PAGE_SIZE - 1) // OLD_HOME_PAGE_SIZE)
    for number in range(2, last + 3):
        dest = out / "page" / str(number)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "index.html").write_text(
            redirect_page("../../all-episodes/index.html"),
            encoding="utf-8",
        )
        rules.append(f"/page/{number} /all-episodes/ 301")
        rules.append(f"/page/{number}/ /all-episodes/ 301")
    return rules


def write_cutover(out: Path, episode_count: int = 0) -> None:
    """Address redirects and the 404 page."""
    rules = []
    for folder, relative, absolute in REDIRECTS:
        dest = out / folder / "index.html"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(redirect_page("../" + relative), encoding="utf-8")
        rules.append(f"/{folder} {absolute} 301")
        rules.append(f"/{folder}/ {absolute} 301")
    rules.extend(write_old_home_pagers(out, episode_count))
    # Episode numbers with no file (not published yet) go to the main page.
    # Hosts that honor _redirects apply this only when the file is absent.
    rules.append("/e:episode / 302")
    (out / "_redirects").write_text("\n".join(rules) + "\n", encoding="utf-8")

    (out / "404.html").write_text(
        notice_page(
            "Страница не найдена — Базовый Блок",
            "Страница не найдена.",
            "/",
            "/css/site.css",
            "/logo.png",
        ),
        encoding="utf-8",
    )
    print(f"Cutover: {len(REDIRECTS)} redirects, 404")


def run_zola(
    build: Path,
    out: Path,
    episodes: list[dict[str, Any]] | None = None,
    logo_copies: list[tuple[Path, str]] | None = None,
) -> None:
    zola_bin = site_root() / ".tools" / "zola"
    if not zola_bin.is_file():
        raise SystemExit(f"missing Zola binary: {zola_bin}")

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    subprocess.run(
        [
            str(zola_bin),
            "--root",
            str(build),
            "build",
            "--output-dir",
            str(out),
            "--force",
        ],
        check=True,
    )

    css_src = site_root() / "shared" / "site.css"
    css_dest = out / "css" / "site.css"
    css_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(css_src, css_dest)
    shared = site_root() / "shared"
    shutil.copy2(shared / "logo.png", out / "logo.png")
    shutil.copy2(shared / "logo-dark.png", out / "logo-dark.png")
    for src, rel in logo_copies or []:
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)

    write_rss(out, episodes or [])
    write_sitemap(out)
    write_robots(out)
    write_cutover(out, len(episodes or []))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="repository root (default: three levels above this script)",
    )
    parser.add_argument(
        "--build",
        type=Path,
        default=None,
        help="staging directory (default: site/zola/.build)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="output directory (default: site/zola/public)",
    )
    args = parser.parse_args()
    root = args.root.resolve() if args.root else repo_root()
    zola = stack_dir()
    build = args.build.resolve() if args.build else zola / ".build"
    out = args.out.resolve() if args.out else zola / "public"

    if Checker(root).run() != 0:
        raise SystemExit("content check failed (scripts/check_content.py); site not built")
    episodes, logo_copies = project(root, build)
    run_zola(build, out, episodes, logo_copies)
    print(f"Built → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
