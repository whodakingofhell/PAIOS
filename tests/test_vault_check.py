from pathlib import Path

import pytest

from vault_check import check, extract_links, has_frontmatter, main

REPO = Path(__file__).resolve().parent.parent


def write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


@pytest.fixture
def vault(tmp_path):
    write(tmp_path, "05 - Knowledge/Knowledge-MOC.md", "---\nt: 1\n---\n[[AI/Agents.md]] [[Ideas]]\n")
    write(tmp_path, "05 - Knowledge/AI/Agents.md", "---\nt: 1\n---\nSee [[../Ideas.md|ideas]] and ![[diagram.png]]\n")
    write(tmp_path, "05 - Knowledge/Ideas.md", "---\nt: 1\n---\nBack to [[Knowledge-MOC#Top]]\n")
    write(tmp_path, "09 - Attachments/diagram.png", "png")
    return tmp_path


def test_clean_vault_has_no_errors(vault):
    r = check(vault)
    assert r.notes == 3
    assert r.broken == []
    assert r.orphans == []
    assert r.missing_frontmatter == []


def test_broken_link_is_reported(vault):
    write(vault, "05 - Knowledge/Ideas.md", "---\nt: 1\n---\n[[Does Not Exist]]\n")
    r = check(vault)
    assert r.broken == [{"note": "05 - Knowledge/Ideas.md", "link": "Does Not Exist"}]


def test_orphan_is_reported(vault):
    write(vault, "02 - Projects/Lonely.md", "nobody links here")
    assert check(vault).orphans == ["02 - Projects/Lonely.md"]


def test_inbox_and_root_notes_are_not_orphans(vault):
    write(vault, "06 - Inbox/new.md", "x")
    write(vault, "handoff.md", "x")
    assert check(vault).orphans == []


def test_self_link_does_not_count_as_incoming(vault):
    write(vault, "02 - Projects/Loop.md", "[[Loop]]")
    assert "02 - Projects/Loop.md" in check(vault).orphans


def test_missing_frontmatter_only_checked_in_knowledge(vault):
    write(vault, "05 - Knowledge/Bare.md", "[[Ideas]]")
    write(vault, "02 - Projects/Bare2.md", "[[Ideas]]")
    r = check(vault)
    assert r.missing_frontmatter == ["05 - Knowledge/Bare.md"]


def test_skipped_dirs_are_ignored(vault):
    write(vault, "skills/x/SKILL.md", "[[broken]]")
    write(vault, "02 - Projects/app/node_modules/pkg/README.md", "[[broken]]")
    assert check(vault).broken == []


def test_links_in_code_are_ignored():
    text = "real [[A]]\n```\n[[B]]\n```\nand `[[C]]`"
    assert extract_links(text) == ["A"]


def test_alias_heading_and_block_are_stripped():
    assert extract_links("[[Note|alias]] [[Note#H]] [[Note^b1]]") == ["Note", "Note", "Note"]


@pytest.mark.parametrize("text,expected", [
    ("---\na: 1\n---\nbody", True),
    ("﻿---\na: 1\n---\n", True),
    ("no header", False),
    ("---\nnever closed", False),
])
def test_frontmatter_detection(text, expected):
    assert has_frontmatter(text) is expected


def test_exit_codes(vault):
    assert main([str(vault)]) == 0
    write(vault, "02 - Projects/Lonely.md", "x")
    assert main([str(vault)]) == 0
    assert main([str(vault), "--strict"]) == 1
    write(vault, "05 - Knowledge/Ideas.md", "---\nt: 1\n---\n[[Gone]]")
    assert main([str(vault)]) == 1


def test_real_vault_has_no_broken_links():
    """Guards the published vault itself: every wikilink must resolve."""
    r = check(REPO)
    assert r.broken == [], r.broken[:10]
