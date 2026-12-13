"""The installer's strings live in localisation files, and the pairs must agree.

The failure this guards against is quiet. WiX resolves an unknown `!(loc.Xxx)`
to the literal text `!(loc.Xxx)` and keeps going, so a String Id present in
en-us.wxl but missing from ja-jp.wxl produces a Japanese installer whose
network field is labelled `!(loc.JtNetLabel)` -- with a successful build, a
valid MSI, a correct SHA-256 and every other check green. It is the same shape
as the defects 1.1.3 fixed: every gate passes and the artefact is wrong.

Reading the built MSI would be better still, but that needs Windows. These
assertions hold on any platform, which is where they run.
"""

import re
from pathlib import Path
from xml.etree import ElementTree

WIX = Path(__file__).resolve().parents[1] / "packaging" / "wix"
WXS = WIX / "jt-snmpd.wxs"
NS = {"wxl": "http://wixtoolset.org/schemas/v4/wxl"}

CULTURES = ("en-us", "ja-jp")


def _strings(culture: str) -> dict[str, str]:
    root = ElementTree.parse(WIX / f"{culture}.wxl").getroot()
    return {e.attrib["Id"]: e.attrib.get("Value", "") for e in root.findall("wxl:String", NS)}


def test_every_culture_file_exists():
    for c in CULTURES:
        assert (WIX / f"{c}.wxl").is_file(), f"{c}.wxl is missing"


def test_the_culture_files_define_the_same_ids():
    sets = {c: set(_strings(c)) for c in CULTURES}
    base = sets["en-us"]
    for c, ids in sets.items():
        missing = sorted(base - ids)
        extra = sorted(ids - base)
        assert not missing, f"{c}.wxl is missing: {missing}"
        assert not extra, f"{c}.wxl defines strings en-us does not: {extra}"


def test_no_string_is_empty_or_left_untranslated():
    """An empty Value renders as nothing at all, which reads as a layout bug."""
    en = _strings("en-us")
    for c in CULTURES:
        for sid, val in _strings(c).items():
            assert val.strip(), f"{c}.wxl: {sid} is empty"
        if c == "en-us":
            continue
        same = [sid for sid, val in _strings(c).items()
                # A string still byte-identical to English is untranslated.
                if val == en.get(sid)]
        assert not same, f"{c}.wxl still carries the English text for: {same}"


def test_every_loc_reference_in_the_wix_source_is_defined():
    """Our own !(loc.Jt*) names. WixUI's own strings come from the toolset."""
    src = WXS.read_text(encoding="utf-8")
    used = set(re.findall(r"!\(loc\.(Jt[A-Za-z0-9_]+)\)", src))
    assert used, "the WiX source no longer references any of our loc strings"
    for c in CULTURES:
        undefined = sorted(used - set(_strings(c)))
        assert not undefined, f"{c}.wxl does not define: {undefined}"


def test_no_localised_string_is_defined_but_unused():
    """Drift in the other direction: a string nobody renders is dead weight."""
    src = WXS.read_text(encoding="utf-8")
    used = set(re.findall(r"!\(loc\.(Jt[A-Za-z0-9_]+)\)", src))
    unused = sorted(set(_strings("en-us")) - used)
    assert not unused, f"defined but never referenced by the WiX source: {unused}"


def test_the_wix_source_carries_no_user_facing_english_left_behind():
    """Everything a user reads has to come from a .wxl, not from the source.

    Checked by requiring that the attributes which render as text are all loc
    references. `Text=` on a Bitmap or Line control is a resource name, not
    prose, so only the ones with spaces in them are treated as text.
    """
    src = WXS.read_text(encoding="utf-8")
    offenders = []
    for attr in ("Text", "Message", "DowngradeErrorMessage"):
        for m in re.finditer(rf'\b{attr}="([^"]*)"', src):
            val = m.group(1)
            if "!(loc." in val or "{\\WixUI_Font" in val:
                continue
            if " " in val.strip():
                line = src[: m.start()].count("\n") + 1
                offenders.append(f"{WXS.name}:{line}: {attr}={val[:60]}")
    assert not offenders, (
        "user-facing text must live in a .wxl so it can be translated:\n  "
        + "\n  ".join(offenders))


def test_the_product_language_is_not_hardcoded():
    """A localised MSI that still claims 1033 misreports its own language."""
    src = WXS.read_text(encoding="utf-8")
    assert 'Language="$(var.ProductLanguage)"' in src
    assert 'Language="1033"' not in src


def test_localisation_files_are_outside_the_english_only_source_rule():
    """The two rules have to stay separable, and this says so out loud.

    `test_the_shipped_program_is_english_only` enumerates deploy/, packaging/
    *.ps1 and packaging/wix/*.wxs. Adding *.wxl to that glob would make the
    Japanese installer unbuildable, and the reason it is excluded -- that a
    localisation file is data rather than program source -- is not obvious from
    reading the glob alone.
    """
    gates = (Path(__file__).resolve().parent / "test_build_gates.py").read_text(encoding="utf-8")
    body = gates.split("def test_the_shipped_program_is_english_only")[1]
    body = body.split("\ndef ")[0]
    assert ".wxl" not in body, (
        "the English-only source rule must not cover .wxl localisation files")


def test_every_culture_is_built_by_both_workflows():
    """A .wxl nobody builds is a language that only exists in the repository.

    release.yml is the one that reaches users, and tests.yml is the one that
    finds out before a tag is pushed -- which is why the MSI is built on every
    push at all: building it only at tag time meant the first Windows build of a
    release happened during the release, and a tag that could not be built had
    already been pushed once.
    """
    wf = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    cultures = sorted(p.stem for p in WIX.glob("*.wxl"))
    assert cultures, "no localisation files found"
    for name in ("release.yml", "tests.yml"):
        body = (wf / name).read_text(encoding="utf-8")
        for c in cultures:
            assert f'"{c}"' in body, f"{name} never builds the {c} installer"


def test_the_workflows_do_not_pick_an_msi_ambiguously():
    """With two MSIs in dist\\, "the first one" is whatever the disk returns.

    The checks that read the ControlEvent, LaunchCondition and Property tables
    are the ones that caught three consecutive broken GUI installs, and they
    assert against the English wizard. Letting them hash or open whichever file
    came back first would make them read a different artefact depending on the
    order of a directory listing.
    """
    wf = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    for name in ("release.yml", "tests.yml"):
        body = (wf / name).read_text(encoding="utf-8")
        for line in body.splitlines():
            if "Get-ChildItem" in line and "jt-snmpd-" in line and "Select-Object -First 1" in line:
                assert "notmatch" in line or "Where-Object" in line, (
                    f"{name} selects an MSI without excluding the other languages:"
                    f"\n  {line.strip()}")
