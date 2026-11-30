#!/usr/bin/env python3
"""Expand speaker-slot initials and fill empty or duplicate timestamps in NNN-transcript.md."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path


STAMP_RE = re.compile(r"^(\((?:(\d{2}):(\d{2}):(\d{2}))?\))\s+(.*)$")
LATIN_CODE_RE = re.compile(r"^[A-Za-z]{1,4}$")
CYR_CODE_RE = re.compile(r"^[А-ЯЁа-яё]{1,4}$")
NAME_WORD_RE = re.compile(r"^[A-Za-zА-ЯЁа-яё][A-Za-zА-ЯЁа-яё-]*$")

# Extra Latin given-name spellings that a letter-by-letter transliteration misses.
GIVEN_LATIN_EXTRA = {
    "александр": ["alexander"],
    "алексей": ["alexey", "aleksey"],
    "дмитрий": ["dmitry", "dmitri"],
    "евгений": ["evgeny", "eugene"],
    "митя": ["mitya"],
    "михаил": ["mikhail", "michael"],
}

LATIN_CHARS = {
    "а": ["a"],
    "б": ["b"],
    "в": ["v"],
    "г": ["g"],
    "д": ["d"],
    "е": ["e"],
    "ё": ["e", "yo"],
    "ж": ["zh"],
    "з": ["z"],
    "и": ["i"],
    "й": ["y", "i"],
    "к": ["k"],
    "л": ["l"],
    "м": ["m"],
    "н": ["n"],
    "о": ["o"],
    "п": ["p"],
    "р": ["r"],
    "с": ["s"],
    "т": ["t"],
    "у": ["u"],
    "ф": ["f"],
    "х": ["kh", "h"],
    "ц": ["ts"],
    "ч": ["ch"],
    "ш": ["sh"],
    "щ": ["shch"],
    "ъ": [""],
    "ы": ["y"],
    "ь": [""],
    "э": ["e"],
    "ю": ["yu"],
    "я": ["ya"],
}

DEFAULT_WORDS_PER_SECOND = 2.0

CYR_TO_LAT_FIRST = {
    "А": "A",
    "Б": "B",
    "В": "V",
    "Г": "G",
    "Д": "D",
    "Е": "E",
    "Ё": "E",
    "Ж": "Z",
    "З": "Z",
    "И": "I",
    "Й": "Y",
    "К": "K",
    "Л": "L",
    "М": "M",
    "Н": "N",
    "О": "O",
    "П": "P",
    "Р": "R",
    "С": "S",
    "Т": "T",
    "У": "U",
    "Ф": "F",
    "Х": "H",
    "Ц": "C",
    "Ч": "C",
    "Ш": "S",
    "Щ": "S",
    "Ы": "Y",
    "Э": "E",
    "Ю": "Y",
    "Я": "Y",
}


@dataclass
class Block:
    line_no: int
    raw: str
    seconds: int | None
    speaker: str
    text: str
    stamp_token: str


@dataclass
class AskItem:
    kind: str
    label: str
    lines: list[int]
    candidates: list[str] = field(default_factory=list)


@dataclass
class Plan:
    name_expansions: list[dict]
    timestamps: list[dict]
    ask: list[AskItem]
    flags: list[str]


def find_repo_root() -> Path:
    starts = [Path.cwd(), Path(__file__).resolve().parent]
    for start in starts:
        for path in [start, *start.parents]:
            if (path / "content" / "episodes").is_dir():
                return path
    return Path.cwd()


def timestamp_to_seconds(h: int, m: int, s: int) -> int:
    return h * 3600 + m * 60 + s


def format_timestamp(seconds: int) -> str:
    if seconds < 0:
        seconds = 0
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def round_seconds(value: float) -> int:
    if value < 0:
        return 0
    return int(value + 0.5)


def word_count(text: str) -> int:
    n = len(text.split())
    return n if n > 0 else 1


def first_latin_letter(word: str) -> str:
    if not word:
        return ""
    ch = word[0].upper()
    if "A" <= ch <= "Z":
        return ch
    return CYR_TO_LAT_FIRST.get(ch, ch)


def name_codes(full_name: str) -> tuple[str, str]:
    words = full_name.split()
    latin = "".join(first_latin_letter(w) for w in words)
    cyr = "".join(w[0].upper() for w in words if w)
    return latin, cyr


def is_letter_code(speaker: str) -> bool:
    return bool(LATIN_CODE_RE.fullmatch(speaker) or CYR_CODE_RE.fullmatch(speaker))


def is_name_word(word: str) -> bool:
    return bool(NAME_WORD_RE.fullmatch(word))


def is_full_name(speaker: str) -> bool:
    return " " in speaker.strip()


def translit_variants(word: str) -> set[str]:
    options = [""]
    for ch in word.casefold():
        pieces = LATIN_CHARS.get(ch)
        if pieces is None:
            if "a" <= ch <= "z":
                pieces = [ch]
            else:
                return set()
        options = [prefix + piece for prefix in options for piece in pieces]
        if len(options) > 48:
            options = options[:48]
    return {item for item in options if item}


def add_alias(index: dict[str, list[str]], alias: str, full_name: str) -> None:
    key = " ".join(alias.casefold().split())
    if len(key.replace(" ", "")) < 2:
        return
    bucket = index.setdefault(key, [])
    if full_name not in bucket:
        bucket.append(full_name)


def episode_roster_names(transcript_path: Path) -> list[str]:
    """Cyrillic names of hosts and guests listed for this episode.

    A reviewer can replace every label for a person with initials.
    The episode file is then the remaining list of who speaks.
    """
    episode_dir = transcript_path.parent
    yml_path = episode_dir / f"{episode_dir.name}-episode.yml"
    if not yml_path.is_file():
        return []
    text = yml_path.read_text(encoding="utf-8")
    slugs = re.findall(r"^\s*-\s*slug:\s*(\S+)\s*$", text, re.M)
    people = find_repo_root() / "content" / "people"
    names: list[str] = []
    for slug in slugs:
        person = people / f"{slug}.md"
        if not person.is_file():
            continue
        person_text = person.read_text(encoding="utf-8")
        match = re.search(r"^name:\s*(.+)$", person_text, re.M)
        if not match:
            continue
        name = match.group(1).strip()
        if name and name not in names:
            names.append(name)
    return names


def people_latin_forms(full_name: str) -> list[str]:
    people = find_repo_root() / "content" / "people"
    if not people.is_dir():
        return []
    forms: list[str] = []
    for path in sorted(people.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        match = re.search(r"^name:\s*(.+)$", text, re.M)
        if not match or match.group(1).strip() != full_name:
            continue
        parts = [part for part in path.stem.split("-") if part]
        if not parts:
            continue
        forms.append(" ".join(parts))
        forms.extend(parts)
    return forms


def speaker_alias_index(full_names: list[str]) -> dict[str, list[str]]:
    """Map a written slot to the full names it can mean.

    A slot may be initials, a given name, a family name, or the full name,
    in Cyrillic or Latin. The value written back is the Cyrillic full name
    of a speaker of this episode.
    """
    index: dict[str, list[str]] = {}
    for name in full_names:
        add_alias(index, name, name)
        words = name.split()
        for word in words:
            add_alias(index, word, name)
            for latin in translit_variants(word):
                add_alias(index, latin, name)
        if words:
            for extra in GIVEN_LATIN_EXTRA.get(words[0].casefold(), []):
                add_alias(index, extra, name)
        latin, cyr = name_codes(name)
        add_alias(index, latin, name)
        add_alias(index, cyr, name)
        word_variants = [sorted(translit_variants(word)) for word in words]
        if word_variants and all(word_variants):
            combos = [""]
            for variants in word_variants:
                combos = [
                    f"{prefix} {piece}".strip()
                    for prefix in combos
                    for piece in variants[:4]
                ]
                if len(combos) > 32:
                    combos = combos[:32]
            for combo in combos:
                add_alias(index, combo, name)
        for form in people_latin_forms(name):
            add_alias(index, form, name)
    return index


def aliases_longest_first(index: dict[str, list[str]]) -> list[str]:
    return sorted(index, key=len, reverse=True)


def match_alias(remainder: str, aliases: list[str]) -> tuple[str, str] | None:
    folded = remainder.casefold()
    for alias in aliases:
        if not folded.startswith(alias):
            continue
        rest = remainder[len(alias) :]
        if rest.startswith(":"):
            return remainder[: len(alias)].strip(), rest[1:].lstrip()
        if rest == "" or rest[0].isspace():
            return remainder[: len(alias)].strip(), rest.lstrip()
    return None


def cyrillic_full_name_before_colon(remainder: str) -> str | None:
    if ":" not in remainder:
        return None
    left, _right = remainder.split(":", 1)
    words = left.split()
    if (
        2 <= len(words) <= 4
        and all(is_name_word(word) for word in words)
        and re.search(r"[А-ЯЁа-яё]", left)
    ):
        return left.strip()
    return None


def split_speaker(remainder: str, aliases: list[str]) -> tuple[str, str]:
    """Take the longest in-file name slot from the start of the line.

    A colon after the slot is optional. A colon later in the sentence stays
    in the spoken text. An all-caps initial token is still a slot when it
    matches nobody, so the planner can ask instead of dropping the line.
    """
    matched = match_alias(remainder, aliases)
    if matched is not None:
        return matched
    token_match = re.match(r"^(\S+)(.*)$", remainder)
    if token_match:
        raw_token = token_match.group(1)
        token = raw_token[:-1] if raw_token.endswith(":") else raw_token
        if is_letter_code(token) and token == token.upper():
            return token, token_match.group(2).lstrip()
    named = cyrillic_full_name_before_colon(remainder)
    if named is not None:
        _left, right = remainder.split(":", 1)
        return named, right.lstrip()
    if ":" in remainder:
        left, right = remainder.split(":", 1)
        left = left.strip()
        if left and " " not in left:
            return left, right.lstrip()
    raise ValueError(
        "expected a speaker slot then the spoken text. "
        "The slot may be initials, a given name, a family name, or a full name, "
        "in Russian or Latin, with or without a colon"
    )


def split_frontmatter(lines: list[str]) -> int:
    """Return the 0-based index where the body starts, or 0 if no frontmatter."""
    if not lines or lines[0].strip() != "---":
        return 0
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return i + 1
    raise ValueError("Unclosed YAML frontmatter")


def parse_stamp(raw: str) -> tuple[str, int | None, str]:
    match = STAMP_RE.match(raw)
    if not match:
        raise ValueError(
            "expected '(HH:MM:SS)' or '()', then a speaker slot and the spoken text"
        )
    stamp_token = match.group(1)
    if match.group(2) is None:
        seconds = None
    else:
        seconds = timestamp_to_seconds(
            int(match.group(2)), int(match.group(3)), int(match.group(4))
        )
    return stamp_token, seconds, match.group(5)


def parse_transcript(path: Path) -> tuple[list[str], list[Block]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    body_start = split_frontmatter(lines)
    pending: list[tuple[int, str, str, int | None, str]] = []
    for idx in range(body_start, len(lines)):
        raw = lines[idx]
        if not raw.strip():
            continue
        line_no = idx + 1
        try:
            stamp_token, seconds, remainder = parse_stamp(raw)
        except ValueError as exc:
            raise ValueError(f"Line {line_no}: {exc}, got: {raw[:80]!r}") from exc
        pending.append((line_no, raw, stamp_token, seconds, remainder))

    full_names: list[str] = []
    seen: set[str] = set()
    definite: list[str | None] = []
    for line_no, _raw, _stamp, _seconds, remainder in pending:
        try:
            named = cyrillic_full_name_before_colon(remainder)
        except ValueError as exc:
            raise ValueError(f"Line {line_no}: {exc}") from exc
        definite.append(named)
    for named in definite:
        if named is not None and named not in seen:
            seen.add(named)
            full_names.append(named)
    for name in episode_roster_names(path):
        if name not in seen:
            seen.add(name)
            full_names.append(name)

    aliases = aliases_longest_first(speaker_alias_index(full_names))
    blocks: list[Block] = []
    for (line_no, raw, stamp_token, seconds, remainder), _named in zip(pending, definite):
        try:
            speaker, text = split_speaker(remainder, aliases)
        except ValueError as exc:
            raise ValueError(f"Line {line_no}: {exc}, got: {raw[:80]!r}") from exc
        blocks.append(
            Block(
                line_no=line_no,
                raw=raw,
                seconds=seconds,
                speaker=speaker,
                text=text,
                stamp_token=stamp_token,
            )
        )
    return lines, blocks


def collect_full_names(blocks: list[Block]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for block in blocks:
        if is_full_name(block.speaker) and block.speaker not in seen:
            seen.add(block.speaker)
            names.append(block.speaker)
    return names


def plan_names(blocks: list[Block], full_names: list[str]) -> tuple[dict[int, str], list[AskItem]]:
    index = speaker_alias_index(full_names)
    expansions: dict[int, str] = {}
    ask_map: dict[tuple[str, str], AskItem] = {}

    def add_ask(kind: str, label: str, line_no: int, candidates: list[str] | None = None) -> None:
        key = (kind, label)
        if key not in ask_map:
            ask_map[key] = AskItem(
                kind=kind,
                label=label,
                lines=[],
                candidates=list(candidates or []),
            )
        item = ask_map[key]
        if line_no not in item.lines:
            item.lines.append(line_no)

    full_set = set(full_names)
    for block in blocks:
        speaker = block.speaker
        if speaker in full_set:
            continue
        key = " ".join(speaker.casefold().split())
        matches = index.get(key, [])
        if len(matches) == 1:
            expansions[block.line_no] = matches[0]
            continue
        if len(matches) > 1:
            add_ask("ambiguous", speaker, block.line_no, matches)
            continue
        words = speaker.split()
        looks_like_name = bool(words) and all(is_name_word(word) or is_letter_code(word) for word in words)
        kind = "unknown" if looks_like_name else "other-temp"
        add_ask(kind, speaker, block.line_no)
    return expansions, list(ask_map.values())


def fill_needed(blocks: list[Block]) -> list[bool]:
    """True for empty () and for a timestamp equal to the last anchor time."""
    need: list[bool] = []
    last_known: int | None = None
    for block in blocks:
        if block.seconds is None:
            need.append(True)
            continue
        if last_known is not None and block.seconds == last_known:
            need.append(True)
            continue
        need.append(False)
        last_known = block.seconds
    return need


def anchor_indices(need: list[bool]) -> list[int]:
    return [i for i, fill in enumerate(need) if not fill]


def span_rate(blocks: list[Block], left: int, right: int) -> float | None:
    t0 = blocks[left].seconds
    t1 = blocks[right].seconds
    if t0 is None or t1 is None:
        return None
    span = t1 - t0
    if span <= 0:
        return None
    total = sum(word_count(blocks[i].text) for i in range(left, right))
    if total <= 0:
        return None
    return span / total


def interpolate_times(blocks: list[Block]) -> tuple[dict[int, int], list[str]]:
    proposed: dict[int, float] = {}
    flags: list[str] = []
    need = fill_needed(blocks)
    anchors = anchor_indices(need)
    if not anchors:
        flags.append("no known timestamps; cannot fill times")
        return {}, flags

    first_anchor = anchors[0]
    if first_anchor > 0:
        t_end = blocks[first_anchor].seconds or 0
        total = sum(word_count(blocks[i].text) for i in range(0, first_anchor))
        cum = 0
        for i in range(0, first_anchor):
            proposed[i] = t_end * (cum / total) if total else 0.0
            cum += word_count(blocks[i].text)

    for left, right in zip(anchors, anchors[1:]):
        t0 = blocks[left].seconds or 0
        t1 = blocks[right].seconds or 0
        span = t1 - t0
        occupiers = range(left, right)
        total = sum(word_count(blocks[i].text) for i in occupiers)
        cum = 0
        for i in occupiers:
            if need[i]:
                frac = (cum / total) if total else 0.0
                proposed[i] = t0 + span * frac
            cum += word_count(blocks[i].text)

    last_anchor = anchors[-1]
    if last_anchor < len(blocks) - 1:
        rate = None
        if len(anchors) >= 2:
            rate = span_rate(blocks, anchors[-2], anchors[-1])
        if rate is None:
            rate = 1.0 / DEFAULT_WORDS_PER_SECOND
            flags.append(
                f"end-of-file fill used default {DEFAULT_WORDS_PER_SECOND:g} words/s"
            )
        t_last = blocks[last_anchor].seconds or 0
        cum = 0
        for i in range(last_anchor, len(blocks)):
            if need[i]:
                proposed[i] = t_last + rate * cum
            cum += word_count(blocks[i].text)

    snapped: dict[int, int] = {}
    prev_sec: int | None = None
    for i, block in enumerate(blocks):
        next_anchor_sec: int | None = None
        remaining_fill = 0
        for j in range(i + 1, len(blocks)):
            if not need[j]:
                next_anchor_sec = blocks[j].seconds
                break
            remaining_fill += 1

        if not need[i]:
            prev_sec = block.seconds
            continue
        value = round_seconds(proposed.get(i, prev_sec or 0))
        if prev_sec is not None:
            value = max(value, prev_sec + 1)
        if next_anchor_sec is not None:
            max_allowed = next_anchor_sec - remaining_fill - 1
            if max_allowed > (prev_sec or -1):
                if value > max_allowed:
                    flags.append(
                        f"line {block.line_no}: clamped to {format_timestamp(max_allowed)}"
                    )
                    value = max_allowed
            elif value >= next_anchor_sec:
                flags.append(
                    f"line {block.line_no}: tight window, {format_timestamp(value)} "
                    f"meets next known {format_timestamp(next_anchor_sec)}"
                )
        snapped[block.line_no] = value
        prev_sec = value
    return snapped, flags


def build_plan(blocks: list[Block], extra_names: list[str] | None = None) -> Plan:
    full_names = collect_full_names(blocks)
    for name in extra_names or []:
        if name not in full_names:
            full_names.append(name)
    expansions, ask = plan_names(blocks, full_names)
    name_rows = [
        {
            "line": line_no,
            "from": next(b.speaker for b in blocks if b.line_no == line_no),
            "to": new_name,
        }
        for line_no, new_name in sorted(expansions.items())
    ]
    times, flags = interpolate_times(blocks)
    time_rows = []
    for block in blocks:
        if block.line_no not in times:
            continue
        new_seconds = times[block.line_no]
        if block.seconds is not None and block.seconds == new_seconds:
            continue
        origin = "()" if block.seconds is None else f"({format_timestamp(block.seconds)})"
        time_rows.append(
            {
                "line": block.line_no,
                "from": origin,
                "to": f"({format_timestamp(new_seconds)})",
                "seconds": new_seconds,
            }
        )
    return Plan(
        name_expansions=name_rows,
        timestamps=time_rows,
        ask=ask,
        flags=flags,
    )


def apply_plan(lines: list[str], blocks: list[Block], plan: Plan) -> list[str]:
    names = {row["line"]: row["to"] for row in plan.name_expansions}
    stamps = {row["line"]: row["seconds"] for row in plan.timestamps}
    out = list(lines)
    for block in blocks:
        if block.line_no not in names and block.line_no not in stamps:
            continue
        new_speaker = names.get(block.line_no, block.speaker)
        if block.line_no in stamps:
            stamp = f"({format_timestamp(stamps[block.line_no])})"
        elif block.seconds is not None:
            stamp = f"({format_timestamp(block.seconds)})"
        else:
            stamp = "()"
        out[block.line_no - 1] = f"{stamp} {new_speaker}: {block.text}"
    return out


def format_report(path: Path, plan: Plan, status: str) -> str:
    parts = [
        f"File: {path}",
        f"Status: {status}",
        f"Name expansions: {len(plan.name_expansions)}",
        f"Timestamps filled or spread: {len(plan.timestamps)}",
    ]
    if plan.name_expansions:
        parts.append("Names:")
        for row in plan.name_expansions:
            parts.append(f"  L{row['line']}: {row['from']} -> {row['to']}")
    if plan.timestamps:
        parts.append("Timestamps:")
        for row in plan.timestamps:
            parts.append(f"  L{row['line']}: {row['from']} -> {row['to']}")
    if plan.ask:
        parts.append("Needs input (no write):")
        for item in plan.ask:
            extra = ""
            if item.candidates:
                extra = " candidates: " + ", ".join(item.candidates)
            lines = ", ".join(str(n) for n in item.lines)
            parts.append(f"  {item.kind}: {item.label} (lines {lines}){extra}")
    if plan.flags:
        parts.append("Flags:")
        for flag in plan.flags:
            parts.append(f"  {flag}")
    return "\n".join(parts)


def resolve_path(args: argparse.Namespace) -> Path:
    if args.path:
        return Path(args.path)
    if args.episode is None:
        raise SystemExit("Provide --episode NNN or --path PATH")
    nnn = str(int(args.episode))
    return find_repo_root() / "content" / "episodes" / nnn / f"{nnn}-transcript.md"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episode", type=int, help="Episode number NNN")
    parser.add_argument("--path", help="Path to NNN-transcript.md")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the plan without writing",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Also print a JSON plan on stdout after the text report",
    )
    args = parser.parse_args(argv)

    path = resolve_path(args)
    if not path.is_file():
        print(f"ERROR: missing transcript: {path}", file=sys.stderr)
        return 1

    try:
        lines, blocks = parse_transcript(path)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if not blocks:
        print(f"ERROR: no transcript blocks in {path}", file=sys.stderr)
        return 1

    plan = build_plan(blocks, episode_roster_names(path))
    if plan.ask:
        status = "needs-input"
        print(format_report(path, plan, status))
        if args.json:
            print(
                json.dumps(
                    {
                        "status": status,
                        "ask": [item.__dict__ for item in plan.ask],
                        "name_expansions": plan.name_expansions,
                        "timestamps": [
                            {k: v for k, v in row.items() if k != "seconds"}
                            for row in plan.timestamps
                        ],
                        "flags": plan.flags,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        return 2

    status = "dry-run" if args.dry_run else "applied"
    if not plan.name_expansions and not plan.timestamps:
        status = "clean-noop"

    if not args.dry_run and status != "clean-noop":
        new_lines = apply_plan(lines, blocks, plan)
        text = "\n".join(new_lines)
        if path.read_text(encoding="utf-8").endswith("\n"):
            text += "\n"
        path.write_text(text, encoding="utf-8")

    print(format_report(path, plan, status))
    if args.json:
        print(
            json.dumps(
                {
                    "status": status,
                    "name_expansions": plan.name_expansions,
                    "timestamps": [
                        {k: v for k, v in row.items() if k != "seconds"}
                        for row in plan.timestamps
                    ],
                    "flags": plan.flags,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
