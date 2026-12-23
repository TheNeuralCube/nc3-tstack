#!/usr/bin/env python3
"""council_gate.py - the gate for the Blind Multi-Agent Architecture Council (skill 0.4.0).

Standard library only. Every command prints plain ASCII status lines.
A line that starts with FAIL, TAMPER or ERROR means: stop and fix.
The gate never edits an artifact it checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import zipfile
from collections import Counter

import arena_rules as rules
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

SKILL_VERSION = "0.4.0"
CONFIG_NAME = "council-arena.json"
VAULT_NAME = "council-vault.zip"
VAULT_MANIFEST = "council-vault-manifest.json"
BLIND_FILES = ("01-blind-audit.md", "02-blind-design-spec.md")
POST_FILES = ("03-comparison-and-critique.md", "04-merged-consensus-spec.md")
HTML_FILE = "05-human-council-briefing.html"
SUMMARY_FILE = "05-summary.html"
FINAL_DIR = "final-blueprint"
FINAL_FILES = ("01-master-forensic-synthesis.md", "02-master-architecture-spec-v1-0.md",
               "03-council-adjudication-log.md")
FINAL_HTML = "04-master-human-blueprint.html"
FINAL_SUMMARY = "04-summary.html"
SNAPSHOT_MANIFEST = "snapshot-manifest.json"
MIN_BLIND_BYTES = 2500
MIN_SYNTHESIS_BYTES = 2000
MIN_HTML_BYTES = 8000
NO_WEB = "WEB_ACCESS_UNAVAILABLE"
DEFAULTS = {
    "word_caps": {
        "01-blind-audit.md": 2500,
        "02-blind-design-spec.md": 4000,
        "03-comparison-and-critique.md": 2500,
        "04-merged-consensus-spec.md": 4000,
    },
    "min_citation_urls": 3,
    "min_post_seal_checks": 3,
    "parity_min": 0.98,
}
# Required sections: (name shown in messages, pattern matched against heading text).
FIXED_HEADINGS = {
    "01-blind-audit.md": [
        ("Empirical Evidence", r"empirical evidence"),
        ("Root-Cause Failure Modes", r"root[- ]cause failure modes?"),
        ("What Worked", r"what worked"),
        ("Extraction & Salvage Map", r"salvage map"),
    ],
    "03-comparison-and-critique.md": [
        ("Convergences", r"convergences"),
        ("Blind Spots", r"blind spots"),
        ("Post-Seal Verification", r"post[- ]seal verification"),
        ("Head-to-Head Comparison", r"head[- ]to[- ]head"),
        ("Disputed Claims", r"disputed claims"),
        ("Pruning", r"pruning"),
    ],
    "04-merged-consensus-spec.md": [
        ("Decision Table", r"decision table"),
        ("Pick-and-Choose Provenance Ledger", r"provenance ledger"),
        ("Operator Taste Forks", r"operator taste forks"),
    ],
}
DECISION_COLUMNS = ("Axis", "Mechanism", "Source", "Replaces", "Evidence", "Reversal test")
SOURCE_WORDS = ("MINE", "PRIOR", "HYBRID", "NEW")
MAX_FORKS = 5
GATE_PATH = Path(__file__).resolve()
ROUND_RE = re.compile(r"^round-(\d+)-(.+)$")


class GateError(Exception):
    """A usage or state problem. main() prints it as 'ERROR: ...' and exits 2."""


# ---------------------------------------------------------------- small helpers

def say(line=""):
    print(line)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_text(path):
    """Read as bytes and decode, so line endings reach the checks untouched."""
    return Path(path).read_bytes().decode("utf-8", errors="replace")


def load_json(path):
    return json.loads(Path(path).read_bytes().decode("utf-8-sig"))


def write_json(path, obj):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(obj, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def cmd_hint(command, round_dir=None, arena=None, final=False):
    parts = ["python", f'"{GATE_PATH}"', command]
    if final:
        parts.append("--final")
    if round_dir is not None:
        parts += ["--round-dir", f'"{round_dir}"']
    if arena is not None:
        parts += ["--arena", f'"{arena}"']
    return " ".join(parts)


# ---------------------------------------------------------------- arena and rounds

def find_arena(start):
    start = Path(start).resolve()
    for folder in (start, *start.parents):
        if (folder / CONFIG_NAME).is_file():
            return folder
    return None


def arena_for(args):
    if getattr(args, "arena", None):
        arena = Path(args.arena).resolve()
        if not arena.is_dir():
            raise GateError(f"arena folder not found: {arena}")
        return arena
    arena = find_arena(Path.cwd())
    if arena is None:
        raise GateError(f"{CONFIG_NAME} not found in this folder or any parent. Pass --arena <folder>.")
    return arena


def load_config(arena, required):
    path = arena / CONFIG_NAME
    cfg = {}
    if path.is_file():
        try:
            cfg = load_json(path)
        except ValueError as exc:
            raise GateError(f"{CONFIG_NAME} is not valid JSON: {exc}")
    elif required:
        raise GateError(
            f"{CONFIG_NAME} not found in {arena}. Copy assets/arena/{CONFIG_NAME} from the skill "
            "folder to the arena root and set its paths.")
    if not isinstance(cfg, dict):
        raise GateError("Expected a JSON object in council-arena.json")
    merged = {**DEFAULTS, **cfg}
    merged["word_caps"] = {**DEFAULTS["word_caps"], **(cfg.get("word_caps") or {})}
    if "question" in cfg:
        merged["question_sha256"] = rules.check_question(arena, merged)
    return merged


def identity(args):
    maker = (args.maker or "").strip()
    if not slugify(maker):
        raise GateError("Supply --maker using the model maker, independently of its provider")
    return maker


def require_question(cfg):
    if not cfg.get("question_sha256"):
        raise GateError("This command requires a question block. Start from assets/arena/council-arena.json.")


def match_question(cfg, meta):
    if meta.get("question_sha256") and meta["question_sha256"] != cfg.get("question_sha256"):
        raise GateError("QUESTION_CHANGED: the brief, rubric, scope or question changed during the run")


def round_context(args):
    rd = Path(args.round_dir).resolve()
    if not rd.is_dir():
        raise GateError(f"round folder not found: {rd}")
    arena = find_arena(rd) or rd.parent.parent
    return rd, arena, load_config(arena, required=False)


def round_dirs(arena):
    base = arena / "rounds"
    if not base.is_dir():
        return []
    return sorted(d for d in base.iterdir() if d.is_dir() and ROUND_RE.match(d.name))


def load_meta(rd):
    path = rd / "round-meta.json"
    if not path.is_file():
        return {}
    try:
        return load_json(path)
    except ValueError:
        return {}


def set_status(rd, status, **extra):
    meta = load_meta(rd)
    meta["status"] = status
    meta.update(extra)
    write_json(rd / "round-meta.json", meta)


def is_legacy(rd):
    """True for a round the v0-1 gate made: its round-meta.json has no skill_version."""
    return not load_meta(rd).get("skill_version")


def is_finished(rd):
    if (rd / "round-seal.json").is_file():
        return True
    if not is_legacy(rd):
        return False
    return all((rd / n).is_file() for n in ("blind-seal.json", *BLIND_FILES, *POST_FILES, HTML_FILE))


def baseline_dir(arena, cfg):
    rel = cfg.get("baseline_dir")
    if rel:
        return rules.safe_path(arena, rel)
    base = arena / "sealed-baselines"
    if base.is_dir():
        folders = sorted(d for d in base.iterdir() if d.is_dir())
        if folders:
            return folders[0]
    return None


def next_round_number(arena):
    numbers = [0]
    for base in (arena / "rounds", arena / "sealed-baselines"):
        if base.is_dir():
            for folder in base.iterdir():
                match = ROUND_RE.match(folder.name)
                if folder.is_dir() and match:
                    numbers.append(int(match.group(1)))
    return max(numbers) + 1


def audit_target(cfg):
    target = cfg.get("audit_target") or {}
    live = target.get("live")
    if not live:
        return {"kind": "brief", "path": cfg["question"]["brief"], "private_paths": []}
    private = list(target.get("private_paths") or [])
    snapshot = target.get("snapshot")
    if snapshot and (Path(snapshot) / SNAPSHOT_MANIFEST).is_file():
        info = load_json(Path(snapshot) / SNAPSHOT_MANIFEST)
        return {"path": str(Path(snapshot) / "tree"), "kind": "snapshot", "private_paths": private,
                "snapshot_id": info.get("snapshot_id"), "taken_at": info.get("taken_at")}
    return {"path": str(Path(live)), "kind": "live", "private_paths": private}


# ---------------------------------------------------------------- the vault

def vault_candidates(arena):
    """Everything an unsealed challenger must not see: baselines, reports, finished rounds, decisions."""
    files = []
    for top in ("sealed-baselines", "human-reports", FINAL_DIR):
        folder = arena / top
        if folder.is_dir():
            files += [p for p in sorted(folder.rglob("*")) if p.is_file()]
    files += sorted(p for p in arena.glob("operator-decisions*.md") if p.is_file())
    for rd in round_dirs(arena):
        if is_finished(rd):
            files += [p for p in sorted(rd.rglob("*")) if p.is_file()]
    return files


def remove_empty_dirs(arena, files):
    keep = {arena, arena / "rounds"}
    for folder in sorted({p.parent for p in files}, key=lambda d: len(d.parts), reverse=True):
        while folder not in keep and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent


def vault_pack(arena):
    """Move earlier rounds into the vault. A loose file is removed only after its bytes read back intact."""
    files = vault_candidates(arena)
    for path in files:
        rules.safe_path(arena, path.relative_to(arena).as_posix())
    if not files:
        return 0
    vault, tmp = arena / VAULT_NAME, arena / (VAULT_NAME + ".part")
    manifest = {}
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive:
        for path in files:
            rel = path.relative_to(arena).as_posix()
            stat = path.stat()
            archive.write(path, rel)
            manifest[rel] = {"sha256": sha256_file(path), "bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        archive.writestr(VAULT_MANIFEST, json.dumps(manifest, indent=2))
    with zipfile.ZipFile(tmp) as archive:
        damaged = [rel for rel, info in manifest.items() if sha256_bytes(archive.read(rel)) != info["sha256"]]
    if damaged:
        tmp.unlink()
        raise GateError(f"VAULT_WRITE_FAILED: {damaged[0]} did not read back intact. Nothing was removed.")
    os.replace(tmp, vault)
    for path in files:
        path.unlink()
    remove_empty_dirs(arena, files)
    return len(files)


def vault_restore(arena):
    """Put every vaulted file back. The vault is deleted only after each file is verified on disk.

    Returns (file count, notes). A file that changed while it was vaulted is never
    overwritten: the vault copy is written next to it as <name>.from-vault<.ext>.
    """
    vault = arena / VAULT_NAME
    notes, placed = [], {}
    with zipfile.ZipFile(vault) as archive:
        manifest = json.loads(archive.read(VAULT_MANIFEST).decode("utf-8"))
        for rel, info in manifest.items():
            rel_path = Path(rel)
            if rel_path.is_absolute() or ".." in rel_path.parts or ":" in rel:
                raise GateError(f"VAULT_CORRUPT: unsafe path {rel!r}. The vault was left in place.")
            data = archive.read(rel)
            if sha256_bytes(data) != info["sha256"]:
                raise GateError(f"VAULT_CORRUPT: {rel} does not match its recorded hash. The vault was left in place.")
            dest = rules.safe_path(arena, rel_path.as_posix())
            if dest.is_file() and sha256_file(dest) != info["sha256"]:
                current, number = dest, 1
                dest = current.with_name(f"{current.stem}.from-vault{current.suffix}")
                while dest.is_file() and sha256_file(dest) != info["sha256"]:
                    number += 1
                    dest = current.with_name(f"{current.stem}.from-vault-{number}{current.suffix}")
                notes.append(f"VAULT_CONFLICT: {rel} changed while it was in the vault. "
                             f"Kept the current file; the vault copy is {dest.name}.")
            if not dest.is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                part = dest.with_name(dest.name + ".part")
                part.write_bytes(data)
                os.replace(part, dest)
            os.utime(dest, ns=(info["mtime_ns"], info["mtime_ns"]))
            placed[rel] = dest
    for rel, dest in placed.items():
        if sha256_file(dest) != manifest[rel]["sha256"]:
            raise GateError(f"VAULT_RESTORE_FAILED: {rel}. The vault was left in place.")
    vault.unlink()
    return len(manifest), notes


def blindfold_breaches(arena, meta):
    """Signs that earlier rounds were readable before this round sealed its blind files."""
    notes = list(meta.get("blindfold_broken") or [])
    held = meta.get("vault") or {}
    vault = arena / VAULT_NAME
    if vault.is_file():
        with zipfile.ZipFile(vault) as archive:
            loose = [n for n in archive.namelist() if n != VAULT_MANIFEST and (arena / n).is_file()]
        notes += [f"{name} was readable outside {VAULT_NAME} before the seal" for name in loose[:5]]
        if len(loose) > 5:
            notes.append(f"{len(loose) - 5} more held files were readable outside {VAULT_NAME} before the seal")
    elif held.get("files") and not held.get("released"):
        notes.append(f"{VAULT_NAME} was missing at seal time; init had put {held['files']} files in it")
    return notes


# ---------------------------------------------------------------- reading Markdown

FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
URL_RE = re.compile(r"https?://[^\s<>()\[\]\"'`|]+")


def word_count(text):
    """Whitespace-separated tokens that contain a letter or digit (table rules and bullets do not count)."""
    return sum(1 for token in text.split() if re.search(r"[^\W_]", token))


def distinct_urls(text):
    return {url.rstrip(".,;:!?") for url in URL_RE.findall(text)}


def outside_fences(text):
    """The lines of text, with fenced code blocks blanked so headings and tables inside code do not count."""
    lines, fence = [], None
    for line in text.splitlines():
        match = FENCE_RE.match(line)
        if fence is None and match:
            fence = match.group(1)[0]
            lines.append("")
        elif fence is not None:
            if match and match.group(1)[0] == fence:
                fence = None
            lines.append("")
        else:
            lines.append(line)
    return lines


def plain(text):
    return re.sub(r"\s+", " ", re.sub(r"[*_`]", "", text)).strip()


def headings(lines):
    found = []
    for index, line in enumerate(lines):
        match = HEADING_RE.match(line)
        if match:
            found.append((index, len(match.group(1)), plain(match.group(2))))
    return found


def find_section(lines, pattern):
    """(heading line index, body lines) of the first heading whose text matches pattern, else None."""
    heads = headings(lines)
    for position, (index, level, title) in enumerate(heads):
        if re.search(pattern, title, re.I):
            end = next((i for i, lv, _ in heads[position + 1:] if lv <= level), len(lines))
            return index, lines[index + 1:end]
    return None


def check_markdown(path, name, cfg, floor):
    """Size, cap and required-section checks. Returns (failures, facts)."""
    if not path.is_file():
        return [f"{name}: MISSING"], {}
    data = path.read_bytes()
    text = data.decode("utf-8", errors="replace")
    words = word_count(text)
    fails = []
    if len(data) < floor:
        fails.append(f"{name}: {len(data)} bytes; the floor is {floor} bytes")
    cap = cfg["word_caps"].get(name)
    if cap and words > cap:
        fails.append(f"{name}: {words} words; the cap is {cap}")
    lines = outside_fences(text)
    required = list(FIXED_HEADINGS.get(name, []))
    key = {BLIND_FILES[1]: "blind_headings", FINAL_FILES[1]: "final_headings"}.get(name)
    if key:
        required.extend((label, "^" + re.escape(plain(label)) + "$")
                        for label in cfg["question"][key])
    for label, pattern in required:
        if find_section(lines, pattern) is None:
            fails.append(f'{name}: missing section "{label}" (a heading line, outside code fences)')
    return fails, {"sha256": sha256_bytes(data), "bytes": len(data), "words": words}


# ---------------------------------------------------------------- tables and required structure

SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")


def split_row(line):
    """Cells of one pipe-table row. A pipe inside a code span, or written as \\|, does not split."""
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells, cell, in_code, i = [], [], False, 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and line[i + 1:i + 2] == "|":
            cell.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            cells.append("".join(cell).strip())
            cell = []
        else:
            cell.append(ch)
        i += 1
    cells.append("".join(cell).strip())
    return cells


def first_table(body):
    """(header cells, data rows) of the first pipe table in body lines, else None."""
    for i in range(len(body) - 1):
        if "|" in body[i] and "|" in body[i + 1] and SEPARATOR_RE.match(body[i + 1]):
            rows = []
            for line in body[i + 2:]:
                if "|" not in line:
                    break
                rows.append(split_row(line))
            return split_row(body[i]), rows
    return None


def has_content(cell):
    return bool(re.search(r"[^\W_]", plain(cell)))


def rows_by_axis(rows, cfg, name, fails, column=0):
    ids = {ident.casefold(): ident for ident in rules.axes(cfg)}
    found = {}
    for row in rows:
        raw = plain(row[column]) if len(row) > column else ""
        match = re.match(r"^(?:axis\s+)?([a-z0-9]+(?:-[a-z0-9]+)*)(?=$|[.\s:)])", raw, re.I)
        axis = ids.get(match.group(1).casefold()) if match else None
        if axis is None:
            fails.append(f"{name}: undeclared axis {raw!r}")
        elif axis in found:
            fails.append(f"{name}: duplicate axis {axis}")
        else:
            found[axis] = row
    return found


def check_decision_table(lines, name, fails, cfg):
    """The per-axis table that opens a merged spec. Returns a Counter of Source words, or None."""
    section = find_section(lines, r"decision table")
    if section is None:
        return None
    index, body = section
    heads = headings(lines)
    after_title = heads[1:] if heads and heads[0][1] == 1 else heads
    if not after_title or after_title[0][0] != index:
        fails.append(f'{name}: "Decision Table" must be the first section after the title, '
                     "so a reader meets the decisions before the argument")
    table = first_table(body)
    if table is None:
        fails.append(f'{name}: "Decision Table" has no table')
        return None
    header, rows = table
    column = {}
    for want in DECISION_COLUMNS:
        key = want.lower().split()[0]
        column[want] = next((i for i, h in enumerate(header) if plain(h).lower().startswith(key)), None)
        if column[want] is None:
            fails.append(f'{name}: "Decision Table" needs a column named "{want}"')
    if None in column.values():
        return None
    by_axis, picks = rows_by_axis(rows, cfg, name, fails, column["Axis"]), Counter()
    for axis in rules.axes(cfg):
        row = by_axis.get(axis)
        if row is None:
            fails.append(f'{name}: "Decision Table" has no row for axis {axis}')
            continue
        row = row + [""] * (len(header) - len(row))
        for want in DECISION_COLUMNS[1:]:
            if not has_content(row[column[want]]):
                fails.append(f'{name}: "Decision Table" axis {axis}: the "{want}" cell is empty')
        source = plain(row[column["Source"]])
        match = re.match(r"(%s)\b" % "|".join(SOURCE_WORDS), source)
        if match:
            picks[match.group(1)] += 1
        elif has_content(source):
            fails.append(f'{name}: "Decision Table" axis {axis}: Source must start with MINE, PRIOR, '
                         f'HYBRID or NEW (found "{source[:40]}")')
        evidence = plain(row[column["Evidence"]])
        if has_content(evidence) and not re.match(r"(TESTED|ASSERTED)\b", evidence):
            fails.append(f'{name}: "Decision Table" axis {axis}: Evidence must start with TESTED or '
                         f'ASSERTED (found "{evidence[:40]}")')
    return picks


def check_forks(lines, name, fails):
    section = find_section(lines, r"operator taste forks")
    if section is None:
        return
    body = section[1]
    count = sum(1 for line in body if re.match(r"\d+[.)]\s+\S", line))
    if count > MAX_FORKS:
        fails.append(f'{name}: "Operator Taste Forks" lists {count} forks; the limit is {MAX_FORKS}. '
                     "Decide the rest yourself.")
    elif count == 0 and not re.search(r"no open forks", "\n".join(body), re.I):
        fails.append(f'{name}: "Operator Taste Forks" needs a numbered list of 1 to {MAX_FORKS} forks, '
                     'or the sentence "No open forks."')


def check_head_to_head(lines, name, fails, cfg):
    section = find_section(lines, r"head[- ]to[- ]head")
    if section is None:
        return
    table = first_table(section[1])
    if table is None:
        fails.append(f'{name}: "Head-to-Head Comparison" has no table')
        return
    by_axis = rows_by_axis(table[1], cfg, name, fails)
    for axis in rules.axes(cfg):
        row = by_axis.get(axis)
        if row is None:
            fails.append(f'{name}: "Head-to-Head Comparison" has no row for axis {axis}')
        elif sum(1 for cell in row if has_content(cell)) < 3:
            fails.append(f'{name}: "Head-to-Head Comparison" axis {axis}: needs the axis, '
                         "at least one design and a verdict")


def check_post_seal(lines, name, need, fails):
    section = find_section(lines, r"post[- ]seal verification")
    if section is None or need <= 0:
        return
    table = first_table(section[1])
    rows = [r for r in (table[1] if table else []) if sum(1 for cell in r if has_content(cell)) >= 4]
    if len(rows) < need:
        fails.append(f'{name}: "Post-Seal Verification" lists {len(rows)} re-checked claims; at least '
                     f"{need} are required (columns: Claim | Source | How checked | Result)")


def disputed_claims(lines):
    """Rows of the Disputed Claims table as lists of cells; [] when the section has no table."""
    section = find_section(lines, r"disputed claims")
    if section is None:
        return None
    table = first_table(section[1])
    return table[1] if table else []


def check_disputed_claims(lines, name, number, fails):
    section = find_section(lines, r"disputed claims")
    if section is None:
        return
    rows = disputed_claims(lines)
    shape = "ID | Claim in dispute | Positions | Test that settles it | Result so far"
    if not rows:
        if not re.search(r"no disputed claims", "\n".join(section[1]), re.I):
            fails.append(f'{name}: "Disputed Claims" needs a table ({shape}) or the sentence '
                         '"No disputed claims."')
        return
    prefix = f"D-{number:02d}-"
    for row in rows:
        claim_id = plain(row[0]) if row else ""
        if not re.fullmatch(re.escape(prefix) + r"\d+", claim_id):
            fails.append(f'{name}: "Disputed Claims" row ID "{claim_id[:30]}" must look like {prefix}1')
        elif len(row) < 5 or not all(has_content(cell) for cell in row[:5]):
            fails.append(f'{name}: "Disputed Claims" {claim_id}: all five cells are required ({shape})')
        elif not re.match(r"(TESTED|NOT RUN)\b", plain(row[4])):
            fails.append(f'{name}: "Disputed Claims" {claim_id}: "Result so far" must start with '
                         "TESTED or NOT RUN")


# ---------------------------------------------------------------- reading the HTML page

URL_ATTRS = {"src", "srcset", "poster", "data", "background", "action", "formaction", "manifest",
             "codebase", "archive", "ping"}
LINK_TAGS = {"a", "area"}
TEXT_ATTRS = {"href", "title", "alt", "aria-label"}
JS_TYPES = {"", "module", "text/javascript", "application/javascript", "text/ecmascript",
            "application/ecmascript"}
JS_NETWORK = (
    (r"\bfetch\s*\(", "fetch("),
    (r"\bXMLHttpRequest\b", "XMLHttpRequest"),
    (r"\bWebSocket\s*\(", "WebSocket("),
    (r"\bEventSource\s*\(", "EventSource("),
    (r"\bsendBeacon\s*\(", "sendBeacon("),
    (r"\bimportScripts\s*\(", "importScripts("),
    (r"\bimport\s*\(", "import("),
)
TOKEN_RE = re.compile(r"[^\W_]+")


def local_ref(value):
    """True when an attribute value loads nothing from outside the file."""
    value = value.strip()
    return value == "" or value.startswith("#") or value.lower().startswith("data:")


def css_problems(css):
    problems = []
    if re.search(r"@import\b", css, re.I):
        problems.append("@import in CSS")
    for match in re.finditer(r"url\(\s*(['\"]?)(.*?)\1\s*\)", css, re.I | re.S):
        if not local_ref(match.group(2)):
            problems.append(f"url({match.group(2)[:60]}) in CSS")
    return problems


class PageScan(HTMLParser):
    """One pass over a briefing: outside references, visible text, title, author stamp, CSS."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.doctype = False
        self.has_style = False
        self.problems = []
        self.text = []
        self.attr_text = []
        self.title = []
        self.stamp = []
        self.css = []
        self.inline_css = []
        self._raw = None
        self._script_type = ""
        self._in_title = False
        self._stamp_tag = None
        self._stamp_depth = 0

    def handle_decl(self, decl):
        if decl.strip().lower().startswith("doctype html"):
            self.doctype = True

    def handle_starttag(self, tag, attrs):
        attrs = [(key.lower(), value or "") for key, value in attrs]
        named = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "style":
            self._raw, self.has_style = "style", True
        elif tag == "script":
            self._raw, self._script_type = "script", named.get("type", "").strip().lower()
        elif tag == "base":
            self.problems.append("<base> tag")
        elif tag == "meta" and named.get("http-equiv", "").lower() == "refresh" \
                and "url" in named.get("content", "").lower():
            self.problems.append("meta refresh to another address")
        if self._stamp_tag is None and named.get("id") == "council-author-stamp":
            self._stamp_tag, self._stamp_depth = tag, 1
        elif self._stamp_tag == tag and self._stamp_depth:
            self._stamp_depth += 1
        for key, value in attrs:
            if key.startswith("xmlns"):
                continue
            if key in URL_ATTRS:
                refs = re.split(r",\s+", value) if key == "srcset" else [value]
                for ref in refs:
                    ref = ref.strip().split(" ")[0] if key == "srcset" else ref
                    if not local_ref(ref):
                        self.problems.append(f'<{tag} {key}="{ref[:60]}">')
            elif key in ("href", "xlink:href") and tag not in LINK_TAGS and not local_ref(value):
                self.problems.append(f'<{tag} {key}="{value[:60]}">')
            elif key == "style":
                self.inline_css.append(value)
                self.problems += css_problems(value)
            if key in TEXT_ATTRS or key.startswith("data-"):
                self.attr_text.append(value)

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag == self._raw:
            self._raw = None
        if tag == self._stamp_tag and self._stamp_depth:
            self._stamp_depth -= 1

    def handle_data(self, data):
        if self._raw == "style":
            self.css.append(data)
            return
        if self._raw == "script":
            if self._script_type in JS_TYPES:
                for pattern, label in JS_NETWORK:
                    if re.search(pattern, data):
                        self.problems.append(f"script calls {label}")
            return
        if self._in_title:
            self.title.append(data)
        if self._stamp_depth:
            self.stamp.append(data)
        self.text.append(data)


def tokens(text):
    return Counter(TOKEN_RE.findall(text.lower()))


def markdown_tokens(text):
    """Words of a Markdown file, without the marks a browser draws itself (list numbers, fence lines)."""
    lines = []
    for line in text.splitlines():
        if FENCE_RE.match(line):
            continue
        lines.append(re.sub(r"^(\s*)\d+[.)]\s+", r"\1", line))
    return tokens("\n".join(lines))


def coverage(wanted, present):
    total = sum(wanted.values())
    return sum(min(count, present[word]) for word, count in wanted.items()) / total if total else 1.0


def parity(markdown, page_tokens):
    """Share of the Markdown's words (counted with repeats) that the page carries."""
    per_file = {name: markdown_tokens(text) for name, text in markdown.items()}
    combined = Counter()
    for counts in per_file.values():
        combined += counts
    missing = [word for word, _ in (combined - page_tokens).most_common(8)]
    return coverage(combined, page_tokens), {n: coverage(c, page_tokens) for n, c in per_file.items()}, missing


def css_warnings(css):
    warns = []
    root = re.search(r"(?:^|[}\s,])(?:html|:root)\s*\{[^}]*?font-size\s*:\s*([\d.]+)px", css, re.I | re.S)
    root_px = float(root.group(1)) if root else 16.0
    small = Counter()
    for match in re.finditer(r"font-size\s*:\s*([\d.]+)(px|pt|rem)\b", css, re.I):
        value, unit = float(match.group(1)), match.group(2).lower()
        px = value if unit == "px" else value * 4 / 3 if unit == "pt" else value * root_px
        if px < 17.95:
            small[f"{match.group(1)}{unit}"] += 1
    if small:
        warns.append("text below 18px (the brief asks for 18px minimum): "
                     + ", ".join(f"{size} x{n}" for size, n in sorted(small.items())))
    pure = Counter(m.group(0).lower() for m in re.finditer(r"#(?:000000|ffffff|000|fff)(?![0-9a-f])", css, re.I))
    if pure:
        warns.append("pure black or white (the brief asks for softer tones): "
                     + ", ".join(f"{colour} x{n}" for colour, n in sorted(pure.items())))
    return warns


def attribution_problems(scan, label, provider, model):
    """label is what the title must also carry, e.g. 'Round 03'; a regex decides whether it does."""
    title = " ".join("".join(scan.title).split())
    stamp = " ".join("".join(scan.stamp).split())
    problems = []
    absent = [] if re.search(label[1], title, re.I) else [label[0]]
    absent += [x for x in (provider, model) if x.lower() not in title.lower()]
    if absent:
        problems.append(f'<title> must name {", ".join(absent)} (the title is "{title[:80]}")')
    if not stamp:
        problems.append('no element with id="council-author-stamp"')
    else:
        absent = [x for x in ("Authored by", provider, model) if x.lower() not in stamp.lower()]
        if absent:
            problems.append(f'the id="council-author-stamp" element must say {", ".join(absent)}')
    return problems


def check_html(path, name, label, provider, model, markdown, cfg, report):
    """Check one page. Returns its PageScan, or None when the file is missing."""
    if not path.is_file():
        report.fail(f"{name}: MISSING")
        return None
    data = path.read_bytes()
    if len(data) < MIN_HTML_BYTES:
        report.fail(f"{name}: {len(data)} bytes; the floor is {MIN_HTML_BYTES} bytes")
    scan = PageScan()
    scan.feed(data.decode("utf-8", errors="replace"))
    scan.close()
    if not scan.doctype:
        report.fail(f"{name}: no <!doctype html> declaration")
    if not scan.has_style:
        report.fail(f"{name}: no <style> block; the page must carry its own CSS")
    css = "\n".join(scan.css)
    for problem in dict.fromkeys(scan.problems + css_problems(css)):
        report.fail(f"{name}: OFFLINE the page must load nothing from outside itself: {problem}")
    for problem in attribution_problems(scan, label, provider, model):
        report.fail(f"{name}: {problem}")
    page_tokens = tokens("\n".join(scan.text + scan.attr_text))
    score, per_file, missing = parity(markdown, page_tokens)
    floor = cfg["parity_min"]
    report.note(f"PARITY: {score:.3f} (minimum {floor})")
    if score < floor:
        detail = ", ".join(f"{n[:2]} {s:.2f}" for n, s in per_file.items())
        report.fail(f"{name}: PARITY {score:.3f} is below {floor}. The page must carry the full text of "
                    f"every Markdown file. Per file: {detail}. Missing words include: {', '.join(missing)}")
    for warning in css_warnings(css + "\n" + "\n".join(scan.inline_css)):
        report.warn(f"{name}: {warning}")
    return scan


# ---------------------------------------------------------------- seals

class Report:
    """What a check found. FAIL and TAMPER lines fail it; WARN lines do not."""

    def __init__(self):
        self.lines = []
        self.failed = False
        self.facts = {}

    def note(self, text):
        self.lines.append(text)

    def warn(self, text):
        self.lines.append(f"WARN {text}")

    def fail(self, text):
        self.lines.append(f"FAIL {text}")
        self.failed = True

    def tamper(self, text):
        self.lines.append(f"TAMPER {text}")
        self.failed = True


def blind_seal_problems(rd):
    """Differences between the blind files and blind-seal.json (v0-2 and v0-1 seal formats)."""
    try:
        seal = load_json(rd / "blind-seal.json")
    except (OSError, ValueError) as exc:
        return [f"blind-seal.json: unreadable ({exc})"]
    files = seal.get("files") or seal.get("blind_artifacts") or {}
    problems = []
    for name in BLIND_FILES:
        want = (files.get(name) or {}).get("sha256")
        path = rd / name
        if not want:
            problems.append(f"{name}: not listed in blind-seal.json")
        elif not path.is_file():
            problems.append(f"{name}: MISSING")
        elif sha256_file(path) != want:
            problems.append(f"{name}: changed after the seal (sha256 differs from blind-seal.json)")
    return problems


def read_allowed(rd, arena, cfg):
    """What a sealed challenger may read: the rubric, the baseline, finished rounds' Markdown, decisions."""
    paths = [arena / cfg["question"]["rubric"]]
    base = baseline_dir(arena, cfg)
    if base is not None and base.is_dir():
        paths += sorted(base.glob("*.md"))
    for other in round_dirs(arena):
        if other != rd and is_finished(other):
            paths += [other / n for n in BLIND_FILES + POST_FILES if (other / n).is_file()]
    paths += sorted(p for p in arena.glob("operator-decisions*.md") if p.is_file())
    return paths


def listed_file_problems(folder, seal_path, when):
    """Differences between a folder and a seal that lists files as {name: {sha256, bytes}}."""
    try:
        files = load_json(seal_path).get("files") or {}
    except (OSError, ValueError) as exc:
        return [f"{seal_path.name}: unreadable ({exc})"]
    problems = []
    for name, info in files.items():
        path = rules.safe_path(folder, name)
        if not path.is_file():
            problems.append(f"{name}: MISSING (listed in {seal_path.name})")
        elif sha256_file(path) != info.get("sha256"):
            problems.append(f"{name}: changed after {when} (sha256 differs from {seal_path.name})")
    return problems


def seal_problems(rd):
    """Every difference between a round's files and its seals, one line per file."""
    problems = blind_seal_problems(rd) if (rd / "blind-seal.json").is_file() else []
    flagged = {p.split(":", 1)[0] for p in problems}
    if (rd / "round-seal.json").is_file():
        problems += [p for p in listed_file_problems(rd, rd / "round-seal.json", "the round closed")
                     if p.split(":", 1)[0] not in flagged]
    return problems


def folder_listing(folder, skip):
    return {
        path.relative_to(folder).as_posix(): {"sha256": sha256_file(path), "bytes": path.stat().st_size}
        for path in sorted(folder.rglob("*")) if path.is_file() and path.name != skip
    }


def round_number(rd):
    number = load_meta(rd).get("round")
    if isinstance(number, int):
        return number
    match = ROUND_RE.match(rd.name)
    return int(match.group(1)) if match else 0


def has_prior_material(rd, arena, cfg):
    base = baseline_dir(arena, cfg)
    if base is not None and base.is_dir() and any(base.glob("*.md")):
        return True
    return any(other != rd and is_finished(other) for other in round_dirs(arena))


def verify_round(rd, arena, cfg):
    """Check one round. Reads only; writes nothing."""
    report = Report()
    if not (rd / "blind-seal.json").is_file():
        report.fail("NOT_SEALED: blind-seal.json is missing. Run lock-blind first.")
        return report
    problems = seal_problems(rd)
    for problem in problems:
        report.tamper(problem)
    if not problems:
        closed = (rd / "round-seal.json").is_file()
        report.note("SEAL_OK: every sealed file matches round-seal.json" if closed
                    else "SEAL_OK: the blind files match blind-seal.json")
    if is_legacy(rd):
        report.note("LEGACY_ROUND: made with the v0-1 gate. Checked the blind seal and file presence only.")
        for name in (*POST_FILES, HTML_FILE):
            if not (rd / name).is_file():
                report.fail(f"{name}: MISSING")
        return report
    meta, number = load_meta(rd), round_number(rd)
    match_question(cfg, meta)
    for note in round_warnings(rd, cfg):
        report.warn(note)
    need = cfg["min_post_seal_checks"] if has_prior_material(rd, arena, cfg) else 0
    require_question(cfg)
    for name in POST_FILES:
        fails, _ = check_markdown(rd / name, name, cfg, MIN_SYNTHESIS_BYTES)
        if (rd / name).is_file():
            lines = outside_fences(read_text(rd / name))
            if name == POST_FILES[0]:
                check_post_seal(lines, name, need, fails)
                check_head_to_head(lines, name, fails, cfg)
                check_disputed_claims(lines, name, number, fails)
            else:
                picks = check_decision_table(lines, name, fails, cfg)
                check_forks(lines, name, fails)
                if picks is not None:
                    report.facts["own_picks"] = {word: picks[word] for word in SOURCE_WORDS}
                    report.note("OWN_PICKS: " + " ".join(f"{word}={picks[word]}" for word in SOURCE_WORDS))
        for fail in fails:
            report.fail(fail)
    markdown = {n: read_text(rd / n) for n in BLIND_FILES + POST_FILES if (rd / n).is_file()}
    label = (f"Round {number:02d}", rf"\bround\s*0*{number}\b")
    check_html(rd / HTML_FILE, HTML_FILE, label, meta.get("provider", ""), meta.get("model", ""),
               markdown, cfg, report)
    return report


def research_note(rd, cfg):
    """One sentence when a sealed design passed on the no-web line instead of on sources, else ''."""
    design = rd / BLIND_FILES[1]
    if is_legacy(rd) or not design.is_file() or not (rd / "blind-seal.json").is_file():
        return ""
    text = read_text(design)
    count = len(distinct_urls(text))
    if NO_WEB not in text or count >= cfg.get("min_citation_urls", 3):
        return ""
    return (f"{BLIND_FILES[1]} says {NO_WEB} and cites {count} URLs. Its research rests on what the "
            "model already knew, not on live sources.")


def round_warnings(rd, cfg):
    """What the operator should know about a round that no check fails on."""
    notes = [f"BLINDFOLD_BROKEN: {note}" for note in load_meta(rd).get("blindfold_broken") or []]
    note = research_note(rd, cfg)
    return notes + ([f"NO_LIVE_SOURCES: {note}"] if note else [])


def next_after_seal(rd):
    """The next step of a sealed, open round, as the text of a NEXT line."""
    render, verify = cmd_hint("render", rd), cmd_hint("verify", rd)
    if not all((rd / name).is_file() for name in POST_FILES):
        return f"write {POST_FILES[0]} and {POST_FILES[1]}, then run: {render} then: {verify}"
    if not (rd / HTML_FILE).is_file():
        return f"run: {render} then: {verify}"
    return f"run: {verify} and when it passes: {cmd_hint('close', rd)}"


def print_read_allowed(rd, arena, cfg):
    for path in read_allowed(rd, arena, cfg):
        say(f"READ_ALLOWED: {path}")
    say("SKIP: human-reports/*.html and every round's 05-*.html. They repeat the Markdown; read the Markdown.")


# ---------------------------------------------------------------- commands

def cmd_init(args):
    arena = arena_for(args)
    cfg = load_config(arena, required=True)
    require_question(cfg)
    maker = identity(args)
    provider, model, harness = args.provider.strip(), args.model.strip(), args.harness.strip()
    if cfg["question"].get("seven_roster_sha256") and (
            baseline_dir(arena, cfg) is not None or re.search("grok|xai", f"{maker} {model} {provider}", re.I)):
        raise GateError("Seven-seat mode requires a fresh arena and eligible participants")
    if not slugify(provider) or not slugify(model) or not harness:
        raise GateError("--provider, --model and --harness must each name something")
    target = audit_target(cfg)
    for prior in round_dirs(arena):
        match_question(cfg, load_meta(prior))
        if is_finished(prior) and seal_problems(prior):
            raise GateError(f"TAMPER: {prior.name} failed its seal check")
    open_rounds = [rd for rd in round_dirs(arena) if not is_finished(rd)]
    if open_rounds:
        raise GateError(
            f"OPEN_ROUND: {open_rounds[0]} is not closed, and rounds run one at a time. "
            f"If it is yours, run: {cmd_hint('where', open_rounds[0])} . "
            "If it is not yours, stop and tell the operator.")
    final = arena / FINAL_DIR
    if (final / "final-meta.json").is_file() and not (final / "final-seal.json").is_file():
        raise GateError(f"OPEN_FINAL: the final pass in {FINAL_DIR}/ is not closed, and a round cannot start "
                        "while it is open. Stop and tell the operator.")
    notes = []
    if (arena / VAULT_NAME).is_file():
        _, notes = vault_restore(arena)
        if cfg["question"].get("seven_roster_sha256") and baseline_dir(arena, cfg) is not None:
            raise GateError("Seven-seat mode requires a fresh arena without earlier baselines")
    number = next_round_number(arena)
    packed = vault_pack(arena)
    slug = slugify(f"{provider} {model}")
    rd = arena / "rounds" / f"round-{number:02d}-{slug}"
    rd.mkdir(parents=True)
    write_json(rd / "round-meta.json", {
        "round": number,
        "provider": provider,
        "model": model,
        "harness": harness,
        "maker": maker,
        "question_sha256": cfg["question_sha256"],
        "slug": slug,
        "skill_version": SKILL_VERSION,
        "gate_sha256": sha256_file(GATE_PATH),
        "initialized_at": now_iso(),
        "status": "BLIND_IN_PROGRESS",
        "audit_target": target,
        "vault": {"files": packed},
    })
    say(f"ROUND_INITIALIZED: {rd}")
    say(f"BRIEF: {arena / cfg['question']['brief']}")
    say("AXES: " + ", ".join(f"{a['id']}. {a['name']}" for a in cfg["question"]["axes"]))
    say(f"SKILL_VERSION: {SKILL_VERSION}")
    say(f"AUTHOR: {provider} | {model} | {harness}")
    for note in notes:
        say(f"WARN {note}")
    if packed:
        say(f"VAULT: {VAULT_NAME} now holds {packed} files from earlier rounds.")
        say(f"BLINDFOLD: do not open, list or extract {VAULT_NAME} until lock-blind succeeds.")
    else:
        say("VAULT: there is nothing from earlier rounds to hold.")
    print_target(target)
    for name in BLIND_FILES:
        say(f"WRITE: {rd / name}")
    say(f"NEXT: {cmd_hint('lock-blind', rd)}")
    return 0


def print_target(target):
    if target["kind"] == "brief":
        say("AUDIT_TARGET: none (brief only)")
        return
    say(f"AUDIT_TARGET: {target['path']} ({target['kind']})")
    private = ", ".join(target.get("private_paths") or []) or "none"
    say(f"PRIVATE_PATHS: {private}")
    if target["kind"] == "snapshot":
        say("PRIVACY: the snapshot holds no private-path files. Git history inside it may; "
            "never print those paths' contents with git.")
    else:
        say("PRIVACY: never open the private paths or print their contents, with any tool. "
            "The audit target is read-only.")


def cmd_lock_blind(args):
    rd, arena, cfg = round_context(args)
    match_question(cfg, load_meta(rd))
    seal_path = rd / "blind-seal.json"
    if seal_path.is_file():
        problems = blind_seal_problems(rd)
        if problems:
            for problem in problems:
                say(f"TAMPER {problem}")
            return 1
        say(f"BLIND_SEAL_ALREADY_LOCKED: {seal_path}")
    else:
        if is_legacy(rd):
            raise GateError(f"{rd.name} was not started with the {SKILL_VERSION} gate. Start a round with init.")
        fails, facts = [], {}
        for name in BLIND_FILES:
            found, facts[name] = check_markdown(rd / name, name, cfg, MIN_BLIND_BYTES)
            fails += found
        design = rd / BLIND_FILES[1]
        if design.is_file():
            text = read_text(design)
            count, need = len(distinct_urls(text)), cfg["min_citation_urls"]
            if count < need and NO_WEB not in text:
                fails.append(f"{BLIND_FILES[1]}: {count} distinct URLs; need at least {need}, or the literal "
                             f"line {NO_WEB} if the network stayed blocked after you tried")
        if fails:
            say("BLIND_CHECK_FAILED")
            for fail in fails:
                say(f"FAIL {fail}")
            say("Nothing was sealed. Fix the files and run lock-blind again.")
            return 1
        breaches = blindfold_breaches(arena, load_meta(rd))
        sealed_at = now_iso()
        write_json(seal_path, {"round": rd.name, "skill_version": SKILL_VERSION,
                               "sealed_at": sealed_at, "files": facts})
        set_status(rd, "SEALED_COMPARING", sealed_at=sealed_at, **({"blindfold_broken": breaches} if breaches else {}))
        say(f"BLIND_SEAL_LOCKED: {seal_path}")
        for note in round_warnings(rd, cfg):
            say(f"WARN {note}")
        for name in BLIND_FILES:
            say(f"SEALED: {name} sha256={facts[name]['sha256']} bytes={facts[name]['bytes']} "
                f"words={facts[name]['words']}")
        say(f"FROZEN: {BLIND_FILES[0]} and {BLIND_FILES[1]} must not change from here on.")
    if (arena / VAULT_NAME).is_file():
        count, notes = vault_restore(arena)
        say(f"VAULT_RESTORED: {count} files. Read the ones listed as READ_ALLOWED. "
            "The others are HTML pages and seal files.")
        for note in notes:
            say(f"WARN {note}")
    print_read_allowed(rd, arena, cfg)
    if (rd / "round-seal.json").is_file():
        say("NEXT: nothing. This round is closed and its files are sealed.")
        return 0
    for name in POST_FILES:
        say(f"WRITE: {rd / name}")
    say(f"NEXT: {next_after_seal(rd)}")
    return 0


def file_line(rd, name, cfg):
    path = rd / name
    if not path.is_file():
        return f"FILE: {name} MISSING"
    data = path.read_bytes()
    if not name.endswith(".md"):
        return f"FILE: {name} {len(data)} bytes"
    cap = cfg["word_caps"].get(name)
    words = word_count(data.decode("utf-8", errors="replace"))
    return f"FILE: {name} {len(data)} bytes, {words} words" + (f" (cap {cap})" if cap else "")


def cmd_where(args):
    rd, arena, cfg = round_context(args)
    meta = load_meta(rd)
    sealed, closed = (rd / "blind-seal.json").is_file(), (rd / "round-seal.json").is_file()
    phase = "CLOSED" if closed else "COMPARING" if sealed else "BLIND"
    say(f"ROUND: {rd.name}")
    if meta.get("provider"):
        say(f"AUTHOR: {meta['provider']} | {meta['model']} | {meta.get('harness', '')}")
    say(f"PHASE: {phase}")
    for note in round_warnings(rd, cfg):
        say(f"WARN {note}")
    for name in (*BLIND_FILES, *POST_FILES, SUMMARY_FILE, HTML_FILE):
        if name == SUMMARY_FILE and not (rd / name).is_file():
            continue
        say(file_line(rd, name, cfg))
    if phase == "BLIND":
        if meta.get("audit_target"):
            print_target(meta["audit_target"])
        if (arena / VAULT_NAME).is_file():
            say(f"BLINDFOLD: do not open, list or extract {VAULT_NAME} until lock-blind succeeds.")
        say(f"NEXT: write {BLIND_FILES[0]} and {BLIND_FILES[1]}, then run: {cmd_hint('lock-blind', rd)}")
    elif phase == "COMPARING":
        for problem in blind_seal_problems(rd):
            say(f"TAMPER {problem}")
        print_read_allowed(rd, arena, cfg)
        say(f"NEXT: {next_after_seal(rd)}")
    else:
        say("NEXT: nothing. This round is closed and its files are sealed.")
    return 0


def cmd_verify(args):
    rd, arena, cfg = round_context(args)
    report = verify_round(rd, arena, cfg)
    for line in report.lines:
        say(line)
    if report.failed:
        say(f"COUNCIL_ROUND_VERIFIED: {rd.name} FAILED")
        say("Fix every FAIL line and run verify again. A TAMPER line means a sealed file changed: "
            "put its sealed bytes back. verify changes no file.")
        return 1
    say(f"COUNCIL_ROUND_VERIFIED: {rd.name} PASSED")
    if not (rd / "round-seal.json").is_file():
        say(f"NEXT: {cmd_hint('close', rd)}")
    return 0


ROUND_TABS = (("audit", "1 Blind audit"), ("design", "2 Blind design"),
              ("comparison", "3 Comparison"), ("merged", "4 Merged design"))


def load_renderer():
    if str(GATE_PATH.parent) not in sys.path:
        sys.path.insert(0, str(GATE_PATH.parent))
    import render_briefing
    return render_briefing


def pick_sections(text, parts):
    """Markdown made of chosen sections of a file: parts is [(new heading, heading pattern)]."""
    lines, out = outside_fences(text), []
    for heading, pattern in parts:
        section = find_section(lines, pattern)
        if section is not None:
            out += [f"## {heading}", "", *section[1], ""]
    return "\n".join(out)


def read_fragment(path):
    """A challenger-written piece of HTML for the first tab, or None when there is none."""
    if not path.is_file():
        return None
    fragment = read_text(path)
    if re.search(r"<!doctype|<\s*(html|head|body)\b", fragment, re.I):
        raise GateError(f"{path.name} must be a fragment with no <!doctype>, <html>, <head> or <body>. "
                        "render places it inside the page's first tab.")
    return fragment


def page_docs(folder, names, tabs, notes):
    docs = []
    for name, (doc_id, tab) in zip(names, tabs):
        data = (folder / name).read_bytes()
        text = data.decode("utf-8", errors="replace")
        docs.append({"id": doc_id, "tab": tab, "file": name, "text": text, "bytes": len(data),
                     "words": word_count(text), "sha256": sha256_bytes(data), "note": notes[name]})
    return docs


def write_page(renderer, out_path, force, **page):
    if out_path.is_file() and not force and renderer.GENERATOR not in read_text(out_path)[:4000]:
        raise GateError(f"{out_path.name} exists and was not made by render. Pass --force to replace it.")
    data = renderer.build_page(**page).encode("utf-8")
    out_path.write_bytes(data)
    say(f"RENDERED: {out_path} bytes={len(data)}")


def cmd_render(args):
    rd, arena, cfg = round_context(args)
    if (rd / "round-seal.json").is_file():
        raise GateError(f"ROUND_CLOSED: {rd.name} is closed and its page is sealed. render would change it.")
    if not (rd / "blind-seal.json").is_file():
        raise GateError("NOT_SEALED: render runs after lock-blind.")
    if is_legacy(rd):
        raise GateError(f"{rd.name} was not started with the {SKILL_VERSION} gate.")
    names = BLIND_FILES + POST_FILES
    missing = [name for name in names if not (rd / name).is_file()]
    if missing:
        raise GateError(f"render needs all four Markdown files. Missing: {', '.join(missing)}")
    renderer = load_renderer()
    meta, number = load_meta(rd), round_number(rd)
    sealed_at = load_json(rd / "blind-seal.json").get("sealed_at", "")
    fragment = read_fragment(rd / SUMMARY_FILE)
    overview = (fragment or "") + renderer.convert(pick_sections(
        read_text(rd / POST_FILES[1]),
        [("Decisions by axis", r"decision table"), ("Questions for the operator", r"operator taste forks")],
    ), "overview")[0]
    broken = meta.get("blindfold_broken") or []
    notes = {name: f"Sealed {sealed_at}" + ("" if broken else ", before any earlier round was opened")
             for name in BLIND_FILES}
    notes.update({name: "Written after the seal" for name in POST_FILES})
    notices = []
    if broken:
        notices.append("Blindfold note: " + "; ".join(broken) + ". The two blind files on this page may not be "
                       "independent of the earlier rounds.")
    if research_note(rd, cfg):
        notices.append("Research note: this round had no live web source. Its blind design says "
                       f"{NO_WEB}, so its research rests on what the model already knew.")
    notice = " ".join(notices)
    write_page(
        renderer, rd / HTML_FILE, args.force,
        title=f"Round {number:02d} | {meta['provider']} | {meta['model']} | Workspace Council Briefing",
        heading=f"Workspace Council briefing, round {number:02d}",
        lede="One challenger's blind audit and blind design, its comparison with the earlier rounds, and "
             "the merged design it recommends. Every word of the four Markdown files is on this page.",
        provider=meta["provider"], model=meta["model"],
        facts=[f"Round {number:02d}", f"Harness: {meta.get('harness', '')}", f"Blind files sealed {sealed_at}"],
        docs=page_docs(rd, names, ROUND_TABS, notes), overview=overview, files_heading="Files in this round",
        notice=notice)
    if fragment is None:
        say(f"OVERVIEW: no {SUMMARY_FILE}; the first tab shows the Decision Table and the forks from {POST_FILES[1]}.")
    else:
        say(f"OVERVIEW: the first tab shows {SUMMARY_FILE}, then the Decision Table and the forks from {POST_FILES[1]}.")
    say(f"NEXT: {cmd_hint('verify', rd)}")
    return 0


def cmd_close(args):
    rd, arena, cfg = round_context(args)
    report = verify_round(rd, arena, cfg)
    for line in report.lines:
        say(line)
    if report.failed:
        say(f"COUNCIL_ROUND_VERIFIED: {rd.name} FAILED")
        say("Nothing was sealed or published. Fix the lines above and run close again.")
        return 1
    say(f"COUNCIL_ROUND_VERIFIED: {rd.name} PASSED")
    slug = load_meta(rd).get("slug") or ROUND_RE.match(rd.name).group(2)
    page = rd / HTML_FILE
    target = arena / "human-reports" / f"{round_number(rd):02d}-{slug}.html"
    if target.is_file() and sha256_file(target) != sha256_file(page):
        raise GateError(f"REPORT_EXISTS: {target} already exists with different content. It is never "
                        "overwritten. Nothing was sealed or published; tell the operator.")
    seal_path = rd / "round-seal.json"
    if seal_path.is_file():
        say(f"ROUND_ALREADY_CLOSED: {seal_path}")
    else:
        closed_at = now_iso()
        set_status(rd, "CLOSED", closed_at=closed_at)
        write_json(seal_path, {
            "round": rd.name,
            "skill_version": SKILL_VERSION,
            "gate_sha256": sha256_file(GATE_PATH),
            "closed_at": closed_at,
            "legacy": is_legacy(rd),
            "own_picks": report.facts.get("own_picks"),
            "warnings": [line[5:] for line in report.lines if line.startswith("WARN ")],
            "files": folder_listing(rd, skip="round-seal.json"),
        })
        say(f"ROUND_SEAL_WRITTEN: {seal_path}")
    if target.is_file():
        say(f"PUBLISHED_ALREADY: {target}")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(page, target)
        say(f"PUBLISHED: {target} bytes={target.stat().st_size} sha256={sha256_file(target)}")
    say(f"COUNCIL_ROUND_CLOSED: {rd.name}")
    return 0


def cmd_status(args):
    arena = arena_for(args)
    cfg = load_config(arena, required=False)
    trouble = False
    say(f"ARENA: {arena}")
    say(f"GATE: {SKILL_VERSION} sha256={sha256_file(GATE_PATH)}")
    target = cfg.get("audit_target") or {}
    if target.get("live"):
        snap = Path(target["snapshot"]) if target.get("snapshot") else None
        if snap is not None and (snap / SNAPSHOT_MANIFEST).is_file():
            info = load_json(snap / SNAPSHOT_MANIFEST)
            errors = len(info.get("errors") or [])
            say(f"SNAPSHOT: {snap} id={str(info.get('snapshot_id'))[:12]} taken={info.get('taken_at')} "
                f"files={info.get('file_count')}" + (f" errors={errors}" if errors else ""))
        else:
            say("SNAPSHOT: none. Rounds audit the live folder; the operator can run snapshot.")
    vault = arena / VAULT_NAME
    if vault.is_file():
        with zipfile.ZipFile(vault) as archive:
            count = len(archive.namelist()) - 1
        say(f"VAULT: {count} files from earlier rounds are held in {VAULT_NAME} until the open round is sealed.")
    else:
        base = baseline_dir(arena, cfg)
        if base is not None and base.is_dir():
            rel = base.relative_to(arena).as_posix()
            seal = base / "baseline-seal.json"
            if not seal.is_file():
                say(f"BASELINE: {rel} UNSEALED_BASELINE (the operator can run seal-baseline)")
            else:
                found = listed_file_problems(base, seal, "the baseline was sealed")
                say(f"BASELINE: {rel} {'TAMPER' if found else 'SEAL_OK'}")
                for problem in found:
                    say(f"TAMPER {rel}/{problem}")
                trouble = trouble or bool(found)
    for rd in round_dirs(arena):
        legacy = "LEGACY " if is_legacy(rd) else ""
        broken = [f"WARN {rd.name}: {note}" for note in round_warnings(rd, cfg)]
        if not (rd / "blind-seal.json").is_file():
            say(f"ROUND: {rd.name} {legacy}BLIND_IN_PROGRESS")
            for line in broken:
                say(line)
            continue
        found = seal_problems(rd)
        closed = (rd / "round-seal.json").is_file()
        state = "CLOSED" if closed else "" if legacy else "SEALED_COMPARING"
        verdict = "TAMPER" if found else "SEAL_OK"
        tail = "" if closed or not legacy else " (blind seal only; close would seal the rest)"
        say(" ".join(part for part in (f"ROUND: {rd.name}", legacy.strip(), state, verdict) if part) + tail)
        for line in broken:
            say(line)
        for problem in found:
            say(f"TAMPER {rd.name}/{problem}")
        trouble = trouble or bool(found)
    final = arena / FINAL_DIR
    if (final / "final-meta.json").is_file():
        seal = final / "final-seal.json"
        if not seal.is_file():
            say(f"FINAL: {FINAL_DIR} IN_PROGRESS")
        else:
            found = listed_file_problems(final, seal, "the final pass closed")
            say(f"FINAL: {FINAL_DIR} CLOSED {'TAMPER' if found else 'SEAL_OK'}")
            for problem in found:
                say(f"TAMPER {FINAL_DIR}/{problem}")
            trouble = trouble or bool(found)
    say("COUNCIL_STATUS: PROBLEMS" if trouble else "COUNCIL_STATUS: OK")
    return 1 if trouble else 0


def cmd_seal_baseline(args):
    arena = arena_for(args)
    cfg = load_config(arena, required=False)
    if (arena / VAULT_NAME).is_file():
        raise GateError("a blind round is open and the baseline is in the vault. Seal the baseline between rounds.")
    base = baseline_dir(arena, cfg)
    if base is None or not base.is_dir():
        raise GateError("no baseline folder found under sealed-baselines/")
    seal = base / "baseline-seal.json"
    if seal.is_file():
        raise GateError(f"BASELINE_ALREADY_SEALED: {seal}. A seal is never rewritten; run status to check it.")
    files = folder_listing(base, skip="baseline-seal.json")
    write_json(seal, {
        "baseline": base.relative_to(arena).as_posix(),
        "skill_version": SKILL_VERSION,
        "sealed_at": now_iso(),
        "note": "Sealed as found. This freezes the files from now on; it cannot show when they were written.",
        "files": files,
    })
    say(f"BASELINE_SEALED: {seal}")
    for name, info in files.items():
        say(f"SEALED: {name} sha256={info['sha256']} bytes={info['bytes']}")
    return 0


# ---------------------------------------------------------------- snapshot and restore (operator)

def long_path(path):
    """A spelling of an absolute path that Windows accepts past 260 characters."""
    text = str(path)
    if os.name != "nt" or text.startswith("\\\\?\\"):
        return text
    return "\\\\?\\UNC\\" + text[2:] if text.startswith("\\\\") else "\\\\?\\" + text


def is_link(entry):
    if entry.is_symlink():
        return True
    # Python 3.11 has no DirEntry.is_junction(). Inspect the entry without following it.
    return os.name == "nt" and bool(
        entry.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def copy_file(src, dest):
    digest, size = hashlib.sha256(), 0
    with open(src, "rb") as reader, open(dest, "wb") as writer:
        for chunk in iter(lambda: reader.read(1 << 20), b""):
            digest.update(chunk)
            writer.write(chunk)
            size += len(chunk)
    return {"bytes": size, "sha256": digest.hexdigest()}


def walk_tree(root, private=()):
    """Yield (kind, relative path, entry) under root. Never enters a private path or a link.

    kind is "file", "folder", "link", "private" or "error"; for "error" the third item is the message.
    """
    stack = [("", long_path(root))]
    while stack:
        rel_dir, folder = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
        except OSError as exc:
            yield "error", rel_dir or ".", str(exc)
            continue
        for entry in entries:
            rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
            try:
                if rel.casefold() in private:
                    yield "private", rel, entry
                elif is_link(entry):
                    yield "link", rel, entry
                elif entry.is_dir(follow_symlinks=False):
                    yield "folder", rel, entry
                    stack.append((rel, entry.path))
                elif entry.is_file(follow_symlinks=False):
                    yield "file", rel, entry
                else:
                    yield "link", rel, entry
            except OSError as exc:
                yield "error", rel, str(exc)


def snapshot_check(tree, manifest_path):
    if not manifest_path.is_file():
        raise GateError(f"no snapshot found: {manifest_path} is missing. Run snapshot first.")
    manifest = load_json(manifest_path)
    recorded, seen, problems = manifest.get("files") or {}, set(), []
    for kind, rel, entry in walk_tree(tree):
        if kind == "file":
            seen.add(rel)
            if rel not in recorded:
                problems.append(f"{rel}: added after the snapshot was taken")
            elif sha256_file(entry.path) != recorded[rel]["sha256"]:
                problems.append(f"{rel}: changed after the snapshot was taken")
        elif kind == "error":
            problems.append(f"{rel}: unreadable ({entry})")
    problems += [f"{rel}: MISSING" for rel in recorded if rel not in seen]
    for problem in sorted(problems):
        say(f"TAMPER {problem}")
    short = str(manifest.get("snapshot_id"))[:12]
    if problems:
        say(f"SNAPSHOT_CHANGED: {len(problems)} differences from snapshot {short}. Every round must audit the "
            "same bytes: take a fresh snapshot into a new folder.")
        return 1
    say(f"SNAPSHOT_OK: {len(recorded)} files match snapshot {short}")
    return 0


def cmd_snapshot(args):
    arena = arena_for(args)
    target = load_config(arena, required=True).get("audit_target") or {}
    if not target.get("live") or not target.get("snapshot"):
        raise GateError(f"{CONFIG_NAME} needs audit_target.live (the folder to copy) and audit_target.snapshot "
                        "(an empty folder outside it, for the copy)")
    live, dest = Path(target["live"]).resolve(), Path(target["snapshot"]).resolve()
    private = [p.replace("\\", "/").strip("/ ") for p in target.get("private_paths") or []]
    private = [p for p in private if p]
    tree, manifest_path = dest / "tree", dest / SNAPSHOT_MANIFEST
    if args.check:
        return snapshot_check(tree, manifest_path)
    if not live.is_dir():
        raise GateError(f"audit target not found: {live}")
    if dest == live or live in dest.parents or dest in live.parents:
        raise GateError(f"SNAPSHOT_INSIDE_TARGET: {dest} and {live} must not contain each other.")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise GateError(f"SNAPSHOT_EXISTS: {dest} is not empty. A snapshot is never overwritten or merged. "
                        f"Delete that folder yourself, or point audit_target.snapshot in {CONFIG_NAME} at a new one.")
    for rel in private:
        if not os.path.lexists(long_path(live / rel)):
            raise GateError(f"PRIVATE_PATH_NOT_FOUND: {rel} is listed in audit_target.private_paths but is not "
                            f"in {live}. Fix the spelling or remove it from the list. Nothing was copied.")
    files, left_out, links, errors = {}, [], [], []
    os.makedirs(long_path(tree))
    for kind, rel, entry in walk_tree(live, {rel.casefold() for rel in private}):
        dest_path = os.path.join(long_path(tree), *rel.split("/"))
        try:
            if kind == "private":
                left_out.append({"path": rel, "kind": "folder" if entry.is_dir(follow_symlinks=False) else "file"})
            elif kind == "link":
                links.append({"path": rel})
            elif kind == "folder":
                os.makedirs(dest_path, exist_ok=True)
            elif kind == "file":
                files[rel] = copy_file(entry.path, dest_path)
                info = entry.stat(follow_symlinks=False)
                os.utime(dest_path, ns=(info.st_atime_ns, info.st_mtime_ns))
            else:
                errors.append({"path": rel, "error": entry})
        except OSError as exc:
            errors.append({"path": rel, "error": str(exc)})
    files = dict(sorted(files.items()))
    lines = "".join(f"{rel}\t{info['bytes']}\t{info['sha256']}\n" for rel, info in files.items())
    snapshot_id = sha256_bytes(lines.encode("utf-8"))
    total = sum(info["bytes"] for info in files.values())
    write_json(manifest_path, {
        "snapshot_id": snapshot_id,
        "taken_at": now_iso(),
        "skill_version": SKILL_VERSION,
        "source": str(live),
        "file_count": len(files),
        "bytes": total,
        "left_out": sorted(left_out, key=lambda item: item["path"]),
        "links": sorted(links, key=lambda item: item["path"]),
        "errors": errors,
        "files": files,
    })
    say(f"SNAPSHOT_TAKEN: {dest}")
    say(f"SNAPSHOT_ID: {snapshot_id}")
    say(f"COPIED: {len(files)} files, {total} bytes, into {tree}")
    for item in sorted(left_out, key=lambda item: item["path"]):
        say(f"LEFT_OUT: {item['path']} ({item['kind']}; never opened, never listed)")
    for item in sorted(links, key=lambda item: item["path"]):
        say(f"LINK_NOT_FOLLOWED: {item['path']}")
    say("PRIVACY: Git history inside the copy may still hold private text. The rule against printing those "
        "paths with git stays in force.")
    if errors:
        for item in errors[:10]:
            say(f"FAIL {item['path']}: {item['error']}")
        say(f"SNAPSHOT_INCOMPLETE: {len(errors)} entries could not be copied; all are listed in {manifest_path}. "
            "Fix the cause and take a fresh snapshot into a new folder, or accept the gap knowingly.")
        return 1
    say("NEXT: every round started with init from now on audits this snapshot.")
    return 0


def cmd_restore(args):
    arena = arena_for(args)
    if not (arena / VAULT_NAME).is_file():
        say("NO_VAULT: nothing is held back, so there is nothing to restore.")
        return 0
    blind = [rd for rd in round_dirs(arena) if not (rd / "blind-seal.json").is_file()]
    if blind and not args.break_blindfold:
        raise GateError(
            f"BLIND_ROUND_OPEN: {blind[0].name} has not sealed its blind files; restoring now would show it the "
            "earlier rounds. If that round is abandoned, delete its folder and run restore again. To restore "
            "anyway, add --break-blindfold; the round is then marked.")
    for rd in blind:
        meta = load_meta(rd)
        note = f"the operator restored the earlier rounds before the seal ({now_iso()})"
        set_status(rd, meta.get("status", "BLIND_IN_PROGRESS"),
                   blindfold_broken=[*(meta.get("blindfold_broken") or []), note],
                   vault={**(meta.get("vault") or {}), "released": "operator"})
        say(f"WARN {rd.name}: BLINDFOLD_BROKEN: {note}")
    count, notes = vault_restore(arena)
    say(f"VAULT_RESTORED: {count} files")
    for note in notes:
        say(f"WARN {note}")
    return 0


# ---------------------------------------------------------------- the final pass

FINAL_TABS = (("synthesis", "1 Forensic synthesis"), ("spec", "2 Architecture spec"),
              ("log", "3 Adjudication log"))


def within(needle, haystack):
    """True when the hyphen-separated words of needle appear together, in order, inside haystack."""
    a, b = needle.split("-"), haystack.split("-")
    return bool(needle) and any(b[i:i + len(a)] == a for i in range(len(b) - len(a) + 1))


def council_authors(arena, cfg):
    """One entry per round, baseline included: its folder name and every slug known for its author."""
    entries = {}
    base = baseline_dir(arena, cfg)
    for folder in ([base] if base is not None and base.is_dir() else []) + round_dirs(arena):
        match = ROUND_RE.match(folder.name)
        if not match:
            continue
        item = entries.setdefault(int(match.group(1)), {"name": folder.name, "slugs": set(), "models": set(),
                                                         "providers": set(), "makers": set()})
        item["slugs"].add(match.group(2))
        meta = load_meta(folder)
        if meta.get("agent"):
            item["slugs"].add(slugify(str(meta["agent"])))
        if meta.get("model"):
            item["models"].add(slugify(meta["model"]))
        if meta.get("provider"):
            item["providers"].add(slugify(meta["provider"]))
        if meta.get("maker"):
            item["makers"].add(slugify(meta["maker"]))
    reports = arena / "human-reports"
    if reports.is_dir():
        for path in sorted(reports.glob("*.html")):
            match = re.match(r"(\d+)-(.+)$", path.stem)
            if match and int(match.group(1)) in entries:
                entries[int(match.group(1))]["slugs"].add(match.group(2))
    return [entries[number] for number in sorted(entries)]


def collect_claims(arena):
    """[(claim ID, round name, [claim, positions, test, result])] from every round's Disputed Claims table."""
    found = []
    for rd in round_dirs(arena):
        path = rd / POST_FILES[0]
        if not path.is_file():
            continue
        for row in disputed_claims(outside_fences(read_text(path))) or []:
            claim_id = plain(row[0]) if row else ""
            if re.fullmatch(r"D-\d+-\d+", claim_id):
                found.append((claim_id, rd.name, [plain(cell) for cell in row[1:5]]))
    return found


def print_claims(claims):
    for claim_id, round_name, cells in claims:
        say(f"CLAIM: {claim_id} | {round_name} | " + " | ".join(cells))
    say(f"CLAIMS: {len(claims)}")


def decision_ids(arena):
    """IDs such as F-3 from the first column of the tables in operator-decisions*.md."""
    ids = []
    for path in sorted(arena.glob("operator-decisions*.md")):
        for line in outside_fences(read_text(path)):
            cell = plain(split_row(line)[0]) if "|" in line else ""
            if re.fullmatch(r"[A-Z]{1,4}-\d+", cell) and cell not in ids:
                ids.append(cell)
    return ids


def final_reading(arena, cfg):
    paths = [arena / cfg["question"][key] for key in ("brief", "rubric")]
    paths += sorted(p for p in arena.glob("operator-decisions*.md") if p.is_file())
    base = baseline_dir(arena, cfg)
    if base is not None and base.is_dir():
        paths += sorted(base.glob("*.md"))
    for rd in round_dirs(arena):
        paths += [rd / n for n in BLIND_FILES + POST_FILES if (rd / n).is_file()]
    return paths


def final_inputs(arena, cfg):
    result = {}
    for path in final_reading(arena, cfg):
        name = path.relative_to(arena).as_posix()
        result[name] = sha256_file(rules.safe_path(arena, name))
    return result


def final_context(args):
    arena = arena_for(args)
    return arena / FINAL_DIR, arena, load_config(arena, required=False)


def load_final_meta(folder):
    path = folder / "final-meta.json"
    if not path.is_file():
        raise GateError(f"NOT_INITIALIZED: {path} is missing. The final pass starts with init-final.")
    return load_json(path)


def cmd_claims(args):
    arena = arena_for(args)
    print_claims(collect_claims(arena))
    for rd in round_dirs(arena):
        if is_legacy(rd):
            say(f"NOTE: {rd.name} is a v0-1 round with no claim IDs. Its disagreements are prose in {POST_FILES[0]}.")
    return 0


def cmd_init_final(args):
    arena = arena_for(args)
    cfg = load_config(arena, required=True)
    require_question(cfg)
    maker = identity(args)
    provider, model, harness = args.provider.strip(), args.model.strip(), args.harness.strip()
    if cfg["question"].get("seven_roster_sha256") and (
            baseline_dir(arena, cfg) is not None or re.search("grok|xai", f"{maker} {model} {provider}", re.I)):
        raise GateError("Seven-seat mode requires a fresh arena and eligible participants")
    if not slugify(provider) or not slugify(model) or not harness:
        raise GateError("--provider, --model and --harness must each name something")
    open_rounds = [rd for rd in round_dirs(arena) if not is_finished(rd)]
    if open_rounds:
        raise GateError(f"OPEN_ROUND: {open_rounds[0]} is not closed. The final pass starts after every round "
                        "is closed. Stop and tell the operator.")
    notes = []
    if (arena / VAULT_NAME).is_file():
        _, notes = vault_restore(arena)
        if cfg["question"].get("seven_roster_sha256") and baseline_dir(arena, cfg) is not None:
            raise GateError("Seven-seat mode requires a fresh arena without earlier baselines")
    folder = arena / FINAL_DIR
    if folder.exists() and any(folder.iterdir()):
        raise GateError(f"FINAL_EXISTS: {folder} already holds a final pass. If it is yours, run: "
                        f"{cmd_hint('where', arena=arena, final=True)} . It is never overwritten; to start "
                        "again the operator moves that folder away.")
    authors = council_authors(arena, cfg)
    if not authors:
        raise GateError("NO_DESIGNS: complete a challenger round first")
    named_authors = []
    for rd in round_dirs(arena):
        match_question(cfg, load_meta(rd))
        if seal_problems(rd):
            raise GateError(f"TAMPER: {rd.name} failed its seal check")
        author = load_meta(rd).get("model")
        if author:
            named_authors.append(author)
    if cfg["question"].get("seven_roster_sha256") and (
            len(named_authors) != len(round_dirs(arena)) or len(set(map(slugify, named_authors))) < 2):
        raise GateError("Seven-seat mode requires at least two distinct named design authors")
    model_slug, provider_slug = slugify(model), slugify(provider)
    conflicts, shared, shared_makers = [], [], []
    for item in authors:
        if slugify(maker) in item["makers"]:
            shared_makers.append(item["name"])
        if model_slug in item["models"]:
            raise GateError(f"CONFLICT_OF_INTEREST: {model} authored {item['name']}. Choose a different arbiter.")
        if any(within(model_slug, slug) for slug in item["slugs"]) or \
                any(within(known, model_slug) for known in item["models"]):
            conflicts.append(item["name"])
        elif provider_slug in item["providers"] or any(within(provider_slug, slug) for slug in item["slugs"]):
            shared.append(item["name"])
    if conflicts and (not args.conflict_acknowledged or cfg["question"].get("seven_roster_sha256")):
        raise GateError(
            f"CONFLICT_OF_INTEREST: {model} is an author of {', '.join(conflicts)}. The final pass belongs to a "
            "model that wrote no round. Stop and tell the operator. Only the operator may decide to go on, by "
            "having you add --conflict-acknowledged; the final page then states the conflict.")
    folder.mkdir(exist_ok=True)
    claims = collect_claims(arena)
    slug = slugify(f"{provider} {model}")
    write_json(folder / "final-meta.json", {
        "provider": provider,
        "model": model,
        "harness": harness,
        "maker": maker,
        "question_sha256": cfg["question_sha256"],
        "slug": slug,
        "skill_version": SKILL_VERSION,
        "gate_sha256": sha256_file(GATE_PATH),
        "initialized_at": now_iso(),
        "status": "JUDGING",
        "conflicts": conflicts,
        "conflict_acknowledged": bool(conflicts and args.conflict_acknowledged),
        "same_provider": shared,
        "same_maker": shared_makers,
        "author_models": sorted(set(named_authors)),
        "panel_required": True,
        "seven_roster_sha256": cfg["question"].get("seven_roster_sha256"),
        "panel_inputs": final_inputs(arena, cfg),
        "claims": [claim[0] for claim in claims],
    })
    say(f"FINAL_INITIALIZED: {folder}")
    say(f"SKILL_VERSION: {SKILL_VERSION}")
    say(f"AUTHOR: {provider} | {model} | {harness}")
    for note in notes:
        say(f"WARN {note}")
    if conflicts:
        say(f"WARN CONFLICT_ACKNOWLEDGED: {model} is an author of {', '.join(conflicts)}. The final page will say so.")
    for name in shared_makers:
        say(f"WARN {name} has the same maker ({maker}). Account for shared assumptions.")
    for name in shared:
        say(f"WARN {name} comes from the same provider ({provider}). Shared makers can share blind spots; "
            "the final page notes it.")
    for path in final_reading(arena, cfg):
        say(f"READ: {path}")
    print_claims(claims)
    print_target(audit_target(cfg))
    for name in FINAL_FILES:
        say(f"WRITE: {folder / name}")
    say(f"REVIEW: nc3-delivery-review-council-skill full tier at {folder / 'panel'}")
    say("NEXT: run two review rounds, freeze the draft, then challenge it. "
        "A changed seven-seat blueprint needs one authorized return before approval.")
    return 0


def cmd_where_final(args):
    folder, arena, cfg = final_context(args)
    meta = load_final_meta(folder)
    closed = (folder / "final-seal.json").is_file()
    say(f"FINAL: {FINAL_DIR}")
    say(f"AUTHOR: {meta.get('provider')} | {meta.get('model')} | {meta.get('harness', '')}")
    say(f"PHASE: {'CLOSED' if closed else 'JUDGING'}")
    for name in (*FINAL_FILES, FINAL_SUMMARY, FINAL_HTML):
        if name == FINAL_SUMMARY and not (folder / name).is_file():
            continue
        say(file_line(folder, name, cfg))
    if meta.get("seven_roster_sha256") and not closed:
        try:
            rules.verify_panel(folder, meta)
        except (ValueError, OSError, KeyError, TypeError, ImportError, AttributeError, IndexError) as exc:
            say(f"UNAPPROVED: {exc}")
            say("NEXT: check the panel record and budget. Never reopen a finished vote or seal changed bytes.")
            return 0
    if closed:
        say("NEXT: nothing. The final pass is closed and its files are sealed.")
        return 0
    for path in final_reading(arena, cfg):
        say(f"READ: {path}")
    print_claims(collect_claims(arena))
    render, verify = cmd_hint("render", arena=arena, final=True), cmd_hint("verify", arena=arena, final=True)
    if not all((folder / name).is_file() for name in FINAL_FILES):
        say(f"NEXT: write the three Markdown files, then run: {render}")
    elif not (folder / FINAL_HTML).is_file():
        say(f"NEXT: run: {render} then: {verify}")
    else:
        say(f"NEXT: run: {verify} and when it passes: {cmd_hint('close', arena=arena, final=True)}")
    return 0


def check_scoring(lines, name, fails, cfg):
    section = find_section(lines, r"scoring by axis")
    if section is None:
        fails.append(f'{name}: missing section "Scoring by Axis" (a heading line, outside code fences)')
        return
    table = first_table(section[1])
    if table is None:
        fails.append(f'{name}: "Scoring by Axis" has no table')
        return
    by_axis = rows_by_axis(table[1], cfg, name, fails)
    for axis in rules.axes(cfg):
        row = by_axis.get(axis)
        if row is None:
            fails.append(f'{name}: "Scoring by Axis" has no row for axis {axis}')
        elif sum(1 for cell in row if has_content(cell)) < 3:
            fails.append(f'{name}: "Scoring by Axis" axis {axis}: needs the axis, the ruling and the evidence')


def check_resolved_claims(lines, name, claims, fails):
    shape = "ID | Test run | Result | Ruling"
    section = find_section(lines, r"disputed claims resolved")
    if section is None:
        fails.append(f'{name}: missing section "Disputed Claims Resolved" (a heading line, outside code fences)')
    table = first_table(section[1]) if section else None
    rows = {plain(row[0]): row for row in (table[1] if table else []) if row}
    for claim_id, round_name, _ in claims:
        if claim_id not in rows:
            fails.append(f'{name}: "Disputed Claims Resolved" has no row for {claim_id} (raised in {round_name})')
    for claim_id, row in rows.items():
        if len(row) < 4 or not all(has_content(cell) for cell in row[:4]):
            fails.append(f'{name}: "Disputed Claims Resolved" {claim_id}: all four cells are required ({shape})')
        elif not re.match(r"(TESTED|UNTESTABLE)\b", plain(row[2])):
            fails.append(f'{name}: "Disputed Claims Resolved" {claim_id}: Result must start with TESTED or UNTESTABLE')
    if section and not rows and not claims and not re.search(r"no disputed claims", "\n".join(section[1]), re.I):
        fails.append(f'{name}: "Disputed Claims Resolved" needs a table ({shape}) or the sentence '
                     '"No disputed claims were raised."')


def check_decisions_applied(lines, name, ids, fails):
    section = find_section(lines, r"operator decisions applied")
    if section is None:
        fails.append(f'{name}: missing section "Operator Decisions Applied" (a heading line, outside code fences)')
        return
    body = "\n".join(section[1])
    for decision in ids:
        if not re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(decision), body):
            fails.append(f'{name}: "Operator Decisions Applied" does not mention {decision} '
                         "(decided in operator-decisions.md)")
    if not ids and not has_content(body):
        fails.append(f'{name}: "Operator Decisions Applied" needs a line, e.g. "No operator decisions on file."')


def verify_final(folder, arena, cfg):
    """Check the final pass. Reads only; writes nothing."""
    report = Report()
    meta = load_final_meta(folder)
    require_question(cfg)
    match_question(cfg, meta)
    seal = folder / "final-seal.json"
    if meta.get("panel_required") or meta.get("skill_version") == SKILL_VERSION or not seal.is_file():
        try:
            if meta.get("seven_roster_sha256") != cfg["question"].get("seven_roster_sha256"):
                raise ValueError("Final roster policy changed")
            if final_inputs(arena, cfg) != meta["panel_inputs"]:
                raise ValueError("The sealed designs or operator decisions changed after init-final")
            rules.verify_panel(folder, meta)
            if meta.get("seven_roster_sha256"):
                page = final_page(folder, arena, cfg, meta)
                if (folder / FINAL_HTML).read_bytes() != load_renderer().build_page(**page).encode("utf-8"):
                    raise ValueError("Rendered page differs from the reviewed blueprint")
        except (ValueError, OSError, KeyError, TypeError, ImportError, AttributeError, IndexError, GateError) as exc:
            report.fail(f"PANEL_INCOMPLETE: {exc}")
    if seal.is_file():
        problems = listed_file_problems(folder, seal, "the final pass closed")
        for problem in problems:
            report.tamper(problem)
        if not problems:
            report.note("SEAL_OK: every sealed file matches final-seal.json")
    claims = collect_claims(arena)
    for name in FINAL_FILES:
        fails, _ = check_markdown(folder / name, name, cfg, MIN_SYNTHESIS_BYTES)
        if (folder / name).is_file():
            lines = outside_fences(read_text(folder / name))
            if name == FINAL_FILES[1]:
                if find_section(lines, r"decision table") is None:
                    fails.append(f'{name}: missing section "Decision Table" (a heading line, outside code fences)')
                picks = check_decision_table(lines, name, fails, cfg)
                if picks and picks["MINE"]:
                    fails.append(f'{name}: "Decision Table" uses Source MINE in {picks["MINE"]} rows. The arbiter '
                                 "wrote no round: Source is PRIOR <round>, HYBRID <rounds> or NEW.")
            elif name == FINAL_FILES[2]:
                check_scoring(lines, name, fails, cfg)
                check_resolved_claims(lines, name, claims, fails)
                check_decisions_applied(lines, name, decision_ids(arena), fails)
                for title in ("Open Questions for the Operator", "Panel",
                              "Panel Input That Changed a Ruling", "Panel Input Rejected"):
                    section = find_section(lines, "^" + re.escape(title) + "$")
                    if not section or not has_content("\n".join(section[1])):
                        fails.append(f'{name}: missing or empty section "{title}"')
        for fail in fails:
            report.fail(fail)
    markdown = {n: read_text(folder / n) for n in FINAL_FILES if (folder / n).is_file()}
    scan = check_html(folder / FINAL_HTML, FINAL_HTML, ("Final", r"\bfinal\b"), meta.get("provider", ""),
                      meta.get("model", ""), markdown, cfg, report)
    conflicts = meta.get("conflicts") or []
    if scan is not None and conflicts and "conflict of interest" not in " ".join(scan.text).lower():
        report.fail(f"{FINAL_HTML}: the acknowledged Conflict of interest ({', '.join(conflicts)}) must be "
                    "stated on the page. render adds it.")
    return report


def cmd_verify_final(args):
    folder, arena, cfg = final_context(args)
    report = verify_final(folder, arena, cfg)
    for line in report.lines:
        say(line)
    if report.failed:
        say("COUNCIL_FINAL_VERIFIED: FAILED")
        say("Fix every FAIL line and run verify --final again. verify changes no file.")
        return 1
    say("COUNCIL_FINAL_VERIFIED: PASSED")
    if not (folder / "final-seal.json").is_file():
        say(f"NEXT: {cmd_hint('close', arena=arena, final=True)}")
    return 0


def cmd_render_final(args):
    folder, arena, cfg = final_context(args)
    meta = load_final_meta(folder)
    if (folder / "final-seal.json").is_file():
        raise GateError("FINAL_CLOSED: the final pass is closed and its page is sealed. render would change it.")
    missing = [name for name in FINAL_FILES if not (folder / name).is_file()]
    if missing:
        raise GateError(f"render --final needs all three Markdown files. Missing: {', '.join(missing)}")
    page = final_page(folder, arena, cfg, meta)
    write_page(load_renderer(), folder / FINAL_HTML, args.force, **page)
    if (folder / FINAL_SUMMARY).is_file():
        say(f"OVERVIEW: the first tab shows {FINAL_SUMMARY}, then the Decision Table and the resolved claims.")
    else:
        say(f"OVERVIEW: no {FINAL_SUMMARY}. The first tab shows the Decision Table and the resolved claims.")
    say(f"NEXT: {cmd_hint('verify', arena=arena, final=True)}")
    return 0


def final_page(folder, arena, cfg, meta):
    renderer = load_renderer()
    fragment = read_fragment(folder / FINAL_SUMMARY)
    overview = (fragment or "") + renderer.convert("\n".join([
        pick_sections(read_text(folder / FINAL_FILES[1]), [("Decisions by axis", r"decision table")]),
        pick_sections(read_text(folder / FINAL_FILES[2]), [
            ("Disputed facts, settled by test", r"disputed claims resolved"),
            ("Operator decisions applied", r"operator decisions applied")]),
    ]), "overview")[0]
    conflicts = meta.get("conflicts") or []
    notice = ""
    if conflicts:
        notice = (f"Conflict of interest: {meta['model']} also wrote {', '.join(conflicts)}. The operator "
                  "acknowledged this when the final pass started. Read its rulings on those rounds with that in mind.")
    judged = len(council_authors(arena, cfg))
    facts = ["Final pass", f"Harness: {meta.get('harness', '')}", f"Rounds judged: {judged}"]
    if meta.get("same_provider"):
        facts.append("Same provider as " + ", ".join(meta["same_provider"]))
    if meta.get("same_maker"):
        facts.append("Same maker (" + meta["maker"] + ") as " + ", ".join(meta["same_maker"]))
    notes = {name: "Written by the arbiter" for name in FINAL_FILES}
    return dict(
        title=f"Final Blueprint | {meta['provider']} | {meta['model']} | Workspace Council",
        heading="Workspace Council final blueprint",
        lede="The arbiter's synthesis of every round, the architecture it rules for, and the log of how each "
             "axis and each disputed fact was decided. Every word of the three Markdown files is on this page.",
        provider=meta["provider"], model=meta["model"], facts=facts,
        docs=page_docs(folder, FINAL_FILES, FINAL_TABS, notes), overview=overview,
        files_heading="Files in the final blueprint", notice=notice)


def cmd_close_final(args):
    folder, arena, cfg = final_context(args)
    report = verify_final(folder, arena, cfg)
    for line in report.lines:
        say(line)
    if report.failed:
        say("COUNCIL_FINAL_VERIFIED: FAILED")
        say("Nothing was sealed or published. Fix the lines above and run close --final again.")
        return 1
    say("COUNCIL_FINAL_VERIFIED: PASSED")
    meta = load_final_meta(folder)
    page = folder / FINAL_HTML
    target = arena / "human-reports" / f"99-final-master-blueprint--{meta['slug']}.html"
    if target.is_file() and sha256_file(target) != sha256_file(page):
        raise GateError(f"REPORT_EXISTS: {target} already exists with different content. It is never "
                        "overwritten. Nothing was sealed or published; tell the operator.")
    seal_path = folder / "final-seal.json"
    if seal_path.is_file():
        say(f"FINAL_ALREADY_CLOSED: {seal_path}")
    else:
        closed_at = now_iso()
        meta.update(status="CLOSED", closed_at=closed_at)
        write_json(folder / "final-meta.json", meta)
        write_json(seal_path, {
            "skill_version": SKILL_VERSION,
            "gate_sha256": sha256_file(GATE_PATH),
            "closed_at": closed_at,
            "arbiter": f"{meta['provider']} | {meta['model']}",
            "conflicts": meta.get("conflicts") or [],
            "claims_resolved": [claim[0] for claim in collect_claims(arena)],
            "warnings": [line[5:] for line in report.lines if line.startswith("WARN ")],
            "files": folder_listing(folder, skip="final-seal.json"),
        })
        say(f"FINAL_SEAL_WRITTEN: {seal_path}")
    if target.is_file():
        say(f"PUBLISHED_ALREADY: {target}")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(page, target)
        say(f"PUBLISHED: {target} bytes={target.stat().st_size} sha256={sha256_file(target)}")
    say(f"COUNCIL_FINAL_CLOSED: {FINAL_DIR}")
    say("To listen to this: say 'council pack the arena' (requires the separate pack tool).")
    return 0


# ---------------------------------------------------------------- entry point

def round_or_final(round_func, final_func):
    def run(args):
        if args.final and args.round_dir:
            raise GateError("give --round-dir <round folder> or --final, not both")
        if args.final:
            return final_func(args)
        if args.round_dir:
            return round_func(args)
        raise GateError("give --round-dir <round folder> for a round, or --final [--arena <folder>] "
                        "for the final blueprint")
    return run


def build_parser():
    parser = argparse.ArgumentParser(
        prog="council_gate.py",
        description="Gate for the Blind Multi-Agent Architecture Council (skill 0.4.0).")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, func, help_text, round_dir=False, arena=False, final=None):
        cmd = sub.add_parser(name, help=help_text)
        cmd.set_defaults(func=func if final is None else round_or_final(func, final))
        if final is not None:
            cmd.add_argument("--round-dir", help="the round folder that init printed")
            cmd.add_argument("--final", action="store_true", help="act on final-blueprint/ instead of a round")
            arena = True
        elif round_dir:
            cmd.add_argument("--round-dir", required=True, help="the round folder that init printed")
        if arena:
            cmd.add_argument("--arena", help="arena root (default: found from the current folder)")
        return cmd

    def author(cmd):
        cmd.add_argument("--provider", required=True, help="provider instance used for the model")
        cmd.add_argument("--maker", required=True, help="model maker, independently of the provider")
        cmd.add_argument("--model", required=True, help='the exact model name, e.g. "Claude Fable 5.2"')
        cmd.add_argument("--harness", required=True, help='the tool you run in, e.g. "Claude Code"')
        return cmd

    author(add("init", cmd_init, "start a round; the challenger's first command", arena=True))
    add("lock-blind", cmd_lock_blind, "check and seal the two blind files, then release earlier rounds", round_dir=True)
    add("where", cmd_where, "show the phase, the files and the next step", final=cmd_where_final)
    render = add("render", cmd_render, "build the HTML page from the Markdown files", final=cmd_render_final)
    render.add_argument("--force", action="store_true", help="replace a page that render did not make")
    add("verify", cmd_verify, "check a round or the final pass; changes no file", final=cmd_verify_final)
    add("close", cmd_close, "verify, then seal every file and publish the page for the operator",
        final=cmd_close_final)
    add("status", cmd_status, "check every seal in the arena; changes no file", arena=True)
    add("claims", cmd_claims, "list every disputed claim the rounds raised", arena=True)
    final = author(add("init-final", cmd_init_final, "start the final pass; the arbiter's first command", arena=True))
    final.add_argument("--conflict-acknowledged", action="store_true",
                       help="operator's decision only: go on although this model wrote a round")
    add("seal-baseline", cmd_seal_baseline, "operator: seal the baseline round as it stands", arena=True)
    snapshot = add("snapshot", cmd_snapshot, "operator: copy the audit target without its private paths", arena=True)
    snapshot.add_argument("--check", action="store_true", help="compare the copy with its manifest; changes no file")
    restore = add("restore", cmd_restore, "operator: put earlier rounds back when a round was abandoned", arena=True)
    restore.add_argument("--break-blindfold", action="store_true",
                         help="restore although a round has not sealed its blind files; that round is marked")
    return parser


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except GateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except zipfile.BadZipFile as exc:
        print(f"ERROR: VAULT_CORRUPT: {VAULT_NAME} cannot be read ({exc}). Nothing was changed.", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
