"""The Japanese pages, checked for the things bulk translation gets wrong.

None of this judges the Japanese. It catches the mechanical failures that a
reader hits first: a page that claims a language it is not written in, a
switcher that strands the reader, a link into a file that was never created.

Two of these have already fired on real content. A Cyrillic word ("второй")
reached a finished paragraph, and an English word was left sitting inside a
Japanese heading. Both read as a broken page rather than a translated one.
"""

import re
import unicodedata
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"
BASE = "https://jasoncheng7115.github.io/jt-snmpd"

JA = sorted(DOCS.glob("*_ja.md"))

# Latin, the kana and han blocks, fullwidth forms, and the handful of symbols
# the English and Traditional Chinese pages already use.
# The English pages already use the second group (tree drawing in code blocks,
# ❌ in comparison tables, units such as ° and µ), and a translation has to be
# able to carry them over unchanged. Leaving them out made the translators
# replace ❌ with —, which reads as "not applicable" rather than "not provided".
_OK_SYMBOLS = set("—→←·§⚠✅⏳⛔■●▲" "─├└│❌✓°µ×≈≥②")


def _unexpected(ch: str) -> bool:
    o = ord(ch)
    if o < 0x80 or ch in _OK_SYMBOLS:
        return False
    if 0x3000 <= o <= 0x30FF:   # CJK punctuation, hiragana, katakana
        return False
    if 0x4E00 <= o <= 0x9FFF:   # han
        return False
    if 0xFF00 <= o <= 0xFFEF:   # fullwidth
        return False
    return True


def test_there_is_a_japanese_page_for_every_english_one():
    english = {p.stem for p in DOCS.glob("*.md")
               if not p.stem.endswith(("_zh-TW", "_ja")) and p.stem != "phase0-findings"}
    japanese = {p.stem[:-3] for p in JA}
    missing = sorted(english - japanese)
    assert not missing, f"no Japanese page for: {missing}"


def test_no_page_carries_characters_from_another_script():
    offenders = []
    for f in JA:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for ch in line:
                if _unexpected(ch):
                    name = unicodedata.name(ch, "?")
                    offenders.append(f"{f.name}:{i}: {ch!r} U+{ord(ch):04X} {name}")
    assert not offenders, "characters from another script:\n  " + "\n  ".join(offenders[:20])


def test_every_page_switches_to_all_three_languages():
    for f in JA:
        slug = f.stem[:-3]
        head = "\n".join(f.read_text(encoding="utf-8").splitlines()[:14])
        assert f"({BASE}/{slug}.html)" in head, f"{f.name}: no link to English"
        assert f"({BASE}/{slug}_zh-TW.html)" in head, f"{f.name}: no link to Traditional Chinese"
        assert "**日本語**" in head, f"{f.name}: does not mark itself as the current language"


def test_every_page_says_it_is_an_unreviewed_translation():
    """The user asked for this to be stated and for corrections to be invited."""
    for f in JA:
        head = f.read_text(encoding="utf-8")[:1200]
        assert "翻訳" in head, f"{f.name}: does not say it is a translation"
        assert "github.com/jasoncheng7115/jt-snmpd/issues" in head, (
            f"{f.name}: does not say where to report a correction")


def test_japanese_pages_link_to_japanese_pages():
    """A translated page that links onward in English strands the reader.

    Only our own documentation pages are checked. Links to LibreNMS, RFCs and
    the repository itself have no Japanese equivalent to point at.

    The page header is exempt: the language switcher points at the other two
    languages because that is its job, and the translation notice points at the
    English page on purpose, because it is naming the version that governs when
    the two disagree.
    """
    slugs = {p.stem for p in DOCS.glob("*.md") if not p.stem.endswith(("_zh-TW", "_ja"))}
    offenders = []
    for f in JA:
        lines = f.read_text(encoding="utf-8").splitlines()
        start = next(i for i, l in enumerate(lines) if l.startswith("# "))
        body = "\n".join(lines[start:])
        for m in re.finditer(rf"{re.escape(BASE)}/([a-z0-9-]+)\.html", body):
            slug = m.group(1)
            if slug in slugs and f"{slug}_ja" not in m.group(0):
                line = body[: m.start()].count("\n") + 10
                offenders.append(f"{f.name}:{line}: links to the English {slug}.html")
    assert not offenders, "\n  " + "\n  ".join(offenders)


def test_front_matter_marks_the_page_as_japanese():
    for f in JA:
        fm = f.read_text(encoding="utf-8").split("---")[1]
        title = [l for l in fm.splitlines() if l.startswith("title:")]
        assert title, f"{f.name}: no title in the front matter"
        assert "日本語" in title[0], (
            f"{f.name}: the title does not mark the page as Japanese, so it is "
            "indistinguishable from the English one in a list of pages")
