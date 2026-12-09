#!/usr/bin/env python3
"""
Vault health check for the PAIOS Obsidian vault.

    broken links   [[wikilinks]] that point at no note        (error)
    orphans        notes nothing links to                     (warning)
    frontmatter    knowledge notes without a YAML header      (warning)

Exit code is 1 when there are errors (or warnings with --strict), so CI can gate on it.
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

WIKILINK = re.compile(r"(!?)\[\[([^\]\n]+?)\]\]")
FENCE = re.compile(r"```.*?```", re.S)
INLINE_CODE = re.compile(r"`[^`\n]*`")

SKIP_DIRS = {".git", ".obsidian", "node_modules", "skills", "integrations", "copilot", ".claudian",
             "tmp", "vaults", "cron", ".next", "dist", "build", "tests", "scripts"}
ORPHAN_EXEMPT_DIRS = {"06 - Inbox", "07 - Daily", "08 - Templates", "09 - Attachments", "99 - Archive"}
FRONTMATTER_DIRS = {"05 - Knowledge"}


@dataclass
class Report:
    notes: int = 0
    links: int = 0
    broken: List[Dict[str, str]] = field(default_factory=list)
    orphans: List[str] = field(default_factory=list)
    missing_frontmatter: List[str] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return len(self.broken)

    @property
    def warnings(self) -> int:
        return len(self.orphans) + len(self.missing_frontmatter)


def find_notes(root: Path) -> List[Path]:
    notes = []
    for path in root.rglob("*.md"):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        notes.append(path)
    return sorted(notes)


def extract_links(text: str) -> List[str]:
    """Wikilink targets, without aliases, headings or block refs. Code is ignored."""
    text = INLINE_CODE.sub("", FENCE.sub("", text))
    targets = []
    for _, inner in WIKILINK.findall(text):
        target = inner.split("|", 1)[0].split("#", 1)[0].split("^", 1)[0].strip()
        if target:
            targets.append(target)
    return targets


def has_frontmatter(text: str) -> bool:
    text = text.lstrip("﻿")
    return text.startswith("---\n") and "\n---" in text[4:]


class Resolver:
    def __init__(self, root: Path, files: List[Path]):
        self.root = root.resolve()
        self.by_name: Dict[str, List[Path]] = {}
        self.all_files: Set[Path] = set()
        for f in files:
            f = f.resolve()
            self.all_files.add(f)
            self.by_name.setdefault(f.name.lower(), []).append(f)
            self.by_name.setdefault(f.stem.lower(), []).append(f)

    def resolve(self, target: str, source: Path) -> Optional[Path]:
        candidates = [target] if Path(target).suffix else [target + ".md", target]
        for cand in candidates:
            for base in (source.parent, self.root):
                p = (base / cand).resolve()
                if p in self.all_files:
                    return p
        hits = self.by_name.get(Path(target).name.lower())
        return hits[0] if hits else None


def check(root: Path) -> Report:
    root = root.resolve()
    notes = find_notes(root)
    attachments = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in
                   {".png", ".jpg", ".jpeg", ".gif", ".svg", ".pdf", ".webp", ".canvas", ".base"}
                   and not any(part in SKIP_DIRS for part in p.relative_to(root).parts[:-1])]
    resolver = Resolver(root, notes + attachments)
    report = Report(notes=len(notes))
    incoming: Dict[Path, int] = {n.resolve(): 0 for n in notes}

    for note in notes:
        text = note.read_text(encoding="utf-8", errors="replace")
        rel = note.relative_to(root).as_posix()
        if rel.split("/", 1)[0] in FRONTMATTER_DIRS and not has_frontmatter(text):
            report.missing_frontmatter.append(rel)
        for target in extract_links(text):
            report.links += 1
            hit = resolver.resolve(target, note.resolve())
            if hit is None:
                report.broken.append({"note": rel, "link": target})
            elif hit in incoming and hit != note.resolve():
                incoming[hit] += 1

    for path, count in incoming.items():
        rel = path.relative_to(root)
        if count or len(rel.parts) == 1 or rel.parts[0] in ORPHAN_EXEMPT_DIRS:
            continue
        if "MOC" in path.stem or path.stem.lower() in {"readme", "index"}:
            continue
        report.orphans.append(rel.as_posix())
    report.orphans.sort()
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="PAIOS vault health check")
    parser.add_argument("root", nargs="?", default=".", help="Vault root (default: current folder)")
    parser.add_argument("--strict", action="store_true", help="Fail on warnings too")
    parser.add_argument("--json", action="store_true", help="Print the full report as JSON")
    args = parser.parse_args(argv)

    report = check(Path(args.root))
    if args.json:
        print(json.dumps({**report.__dict__, "errors": report.errors, "warnings": report.warnings}, indent=2))
    else:
        print(f"Notes: {report.notes}  Links: {report.links}  "
              f"Broken: {len(report.broken)}  Orphans: {len(report.orphans)}  "
              f"Missing frontmatter: {len(report.missing_frontmatter)}")
        for b in report.broken:
            print(f"  BROKEN  {b['note']} -> [[{b['link']}]]")
        for o in report.orphans:
            print(f"  ORPHAN  {o}")
        for m in report.missing_frontmatter:
            print(f"  NO-FRONTMATTER  {m}")

    failed = report.errors or (args.strict and report.warnings)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
