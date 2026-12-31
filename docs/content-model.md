# Content model and repository layout

Last updated: 2026-12-31

Living description of how domain data is stored in this repository.
Product goals for the public site: `docs/website.md`.
Parked ideas: `_tasks/tasks.md`.

## Root layout

```text
content/                 # domain data (file-backed model)
  articles/
  pages/
  start.yml
  episodes/
  people/
  organizations/
  sponsorships/
site/                    # website project (build reads content/)
docs/                    # product and project writing
_tasks/                  # work tracking (see meta task tracking)
scripts/                 # deterministic tooling
.agents/                 # agent skills and editorial refs
README.md
podcast-info.md
```

## Entities

Episode — `content/episodes/NNN/`

Keep one episode folder (do not split into `public/` vs `internal/` subfolders).
Classify artifacts by role; the site build selects what may go live.

Public-facing (eligible for the site when `status` is `ready` or `catalog`)

- `NNN-episode.yml` — canonical metadata (title, status, dates, hosts/guests, url)
- `NNN-shownotes.md` — full public article (required for `ready` and `catalog`)
- `NNN-transcript.md` / `NNN-readable.md` — optional deep archive on the episode page

Editorial / non-public (stay in git; never copied into the public site output)

- `NNN-shorts.md` — editor map for Shorts/Reels (not a public page)
- `NNN-raw.srt` — canonical raw for `srt-to-transcript` (Whisper Format A, or Format B after `diarize-srt`)
- `NNN-raw-diarized.txt` — optional speaker-track export for `diarize-srt`
- `NNN-raw-undiaried.srt` — Format A preserved when `diarize-srt` rewrites `NNN-raw.srt`
- `.chunks/` — temporary readable-pipeline chunks (gitignored)

Every file name in the folder carries the episode number `NNN`.
No `depth` field; richness = which files exist.
`status`: `draft` | `transcript-reviewed` | `readable-reviewed` | `ready` | `catalog`.
The public site build includes `ready` and `catalog`.
`ready` requires `NNN-readable.md`, `NNN-shownotes.md`, and `url`.
`catalog` requires `NNN-shownotes.md`.
`url` is the canonical page address when the episode has one.
A `catalog` episode stays `catalog` while a transcript is added,
and becomes `ready` after that transcript and a readable file are reviewed.

Site build may use a two-stage flow: (1) project only public-facing inputs into a
gitignored staging tree shaped for the SSG, or load them in memory; (2) generate HTML.
Staging is derived output, not a second source of truth — do not maintain duplicate
readable/shownotes under `content/` for the site.

Person — `content/people/<slug>.md`

- Hosts and guests share one type
- Slugs are chosen manually; ASCII `a-z0-9` with hyphens; unique
- Frontmatter: `slug`, `name`, optional `links` (`website`, `x`, `github`, `telegram`, `linkedin`)
- Bios are not auto-injected into show notes in v1

Organization — `content/organizations/<slug>.yml`

- Companies, protocols, foundations, projects, …
- Guest appearance may set `organization:` slug (affiliation at recording)

Sponsorship — `content/sponsorships/{org}-{first}-{last}.md`

- Time-bounded contract: `organization`, `first_episode`, `last_episode`, ad copy
- `logo`: image path relative to `content/sponsorships/`
  (for example `logos/1inch.png`)
- A file beside that logo, with `-dark` before the extension,
  is the mark on a dark page.
  `logos/1inch-dark.png` is the dark-page mark for `logos/1inch.png`.
- The public site shows that logo on every page
  while the highest episode number in the build
  is inside `first_episode`..`last_episode`.
  The image links to the URL in `Shownotes line`.
  Patreon and Boosty stay on every page alongside those logos.
- Changing `first_episode` or `last_episode` leaves show notes
  already published in older episodes as they were written.
  The range decides the sidebar logo,
  and which new episode receives the sponsor line.
- Not a separate “sponsor org” tree

Topic / `related_episodes` — omitted in v1 (see `_tasks/tasks.md`).

## Episode YAML (v1)

```yaml
episode: 221
title: "ББ-221: …"          # full-string canon for the webpage
status: ready                 # draft | transcript-reviewed | readable-reviewed | ready | catalog

recording_date: 2026-05-22
publication_date: 2026-06-12

hosts:
  - slug: sergei-tikhomirov
guests:
  - slug: mikhail-kudinov
    organization: blockstream # optional

url: https://basicblockradio.com/e221/   # canonical episode webpage
```

`url` is the canonical episode webpage in episode YAML (see `docs/website.md`).
Optional `youtube_url` holds the episode's YouTube watch URL.
Optional `libsyn_item_id` (the Libsyn player) and `audio_url` with `audio_bytes` (the site RSS enclosure)
come from the Libsyn RSS item.
`publication_date` is the release day from the Libsyn RSS `pubDate`,
stored as `YYYY-MM-DD` in UTC.
151b, 188b, and 193b have no RSS item.
Their `publication_date` is the date recorded for that page.
When `status: ready`: `url`, `publication_date`, `NNN-readable.md`, and `NNN-shownotes.md` are required.
When `status: catalog`: `publication_date` and `NNN-shownotes.md` are required.
`url` is the canonical page address when the episode has one.
`transcript-reviewed` requires `NNN-transcript.md`.
`readable-reviewed` requires transcript and readable.
Agents create YAML as `draft`. A human sets the next status after each review gate.

Billed roles: `hosts` / `guests` match how the episode credits people (intro/title),
not a permanent staff roster. Zero guests allowed.
Optional `organization` only on guest entries.

Organization records exist for joins; public org pages are not in v1 browse.

## Catalog credits

Catalog episodes include guest names taken from the episode title.
When every name in that title is a regular host and the title names no organization,
those names are filed as hosts.
The other catalog episodes have an empty host list.
Companies named in the title stay in the show notes.

`content/people/historical-review.csv` is the review list for that pass.
Each row is one episode.
`guests` and `hosts` hold the names.
A blank name cell means the title yielded no name on that side.
`OK` in `guests status` or `hosts status` means that side is reviewed.
A row is finished when both status cells are `OK`.

## Articles

`content/articles/index.md` is the «Статьи» page.
`content/articles/<slug>/article.md` is one article.
Files in `images/` are numbered in the order they appear in the article.
`images/sources.txt` records each filename, its caption, and the address the file was saved from.
Downloads that belong to an article live in `files/` next to `article.md`.
The public paths are `/articles/` and `/articles/<slug>/`.

## Site pages

`content/pages/<name>.md` is one top-level public page.
The first `#` heading is the page title.
The public path is `/<name>/`.
A Markdown image with a relative path is copied next to that page.

Pages: `about`, `chat`, `donate`, `for-sponsors`, `best-of-2020`, `bb-bonus-rms`, `ep100an`.
`about-screenshot.png` sits beside `about.md`.

## Start list

`content/start.yml` is the homepage «С чего начать» list.
`episodes` is a non-empty list of mappings.
Each mapping has `slug` (`e095`, `e106b`, …).
The slug must name a published episode.
The checker and the site build both reject a missing file, a duplicate slug, or an unpublished episode.

## Show notes and the site

- `NNN-shownotes.md` is the article source of truth (may duplicate person/org/sponsor/CTA text).
- First line must match `title` in `NNN-episode.yml`.
- Site build: article ← show notes; chrome ← episode YAML (+ optional readable/transcript).
- Compose of repeatable blocks is content-side (`scripts/` / editorial), not HTML join magic.

## Speech artifacts

Minimal frontmatter only:

```yaml
---
episode: 221
---
```

Shorts may add `source: 221-transcript.md`.

## Checker

`python3 scripts/check_content.py` locates the repository from the script file.
The same command works from any working directory.
Relative content paths passed to scripts under `scripts/` are relative to that repository root.
The site build runs the same checks first and stops on any error.

- Filename episode number matches folder and `episode:` in `NNN-episode.yml`
- Show-notes first line equals `title`
- `title` starts with `ББ-{N}:`, or ends with `| ББ-{N}` in the form `Topic | Guest (Company) | ББ-{N}`
- Appearance slugs resolve under `people/` / `organizations/`
- `publication_date` is `YYYY-MM-DD`; required when `status` is `ready` or `catalog`
- `url` is an http(s) page URL; required when `status` is `ready`
- `youtube_url`, when present, is an http(s) URL with a video ID
- `libsyn_item_id`, `audio_url`, and `audio_bytes` required when `status` is `ready` or `catalog`,
  except letter variants (`106b`), which have no Libsyn release
- `NNN-shownotes.md` and `NNN-readable.md` required when `status: ready`
- `NNN-shownotes.md` required when `status: catalog`
- `NNN-transcript.md` required when `status` is `transcript-reviewed` or later
- Implication rules (e.g. readable implies transcript)
- `content/start.yml` names published episode slugs for the homepage start list
- Files that git ignores (local audio and video) are skipped.
  A folder that holds only ignored files is skipped as well:
  a new episode lives on its own branch until publication,
  and `master` may keep its local audio.

Golden real packages (full YAML + show notes + `url`, `status: ready`):
`content/episodes/220/`, `content/episodes/221/`.
