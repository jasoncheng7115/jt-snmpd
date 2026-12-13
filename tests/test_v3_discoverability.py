"""SNMPv3 has to be findable by someone who only ever double-clicks the MSI.

**Why this file exists**

1.1.2 supported SNMPv3 and told nobody. The wizard's settings page asks for the
management networks and a community and stops there, so it reads as "this
product speaks v2c"; the completion page said "Click the Finish button" and
nothing else; the README's installation section never mentioned it; and the
project page's install instructions said only that the two values could be
changed later in config.json. The string `user add` did not appear in either
README or on the project page at all.

Every one of those is defensible on its own. Together they meant a feature that
was built, tested on four machines and verified against a production LibreNMS
could not be reached by the people it was for.

This is the same defect 1.1.1 fixed one layer down, where `rate_pps`,
`rate_burst` and `v3_only` were live settings absent from the file that is
supposed to list the settings. A capability nobody can discover is close to a
capability that is not there, and the fix in both cases is to say so at the
place where the reader is already looking.

The reason SNMPv3 is not *asked for* by the installer is separate and stays:
an MSI property is written to the msiexec log and to Event IDs 1033 and 11707,
so a passphrase handed to an installer ends up in plain text on every machine it
reaches. These assertions pin the signposting, not a change to that rule.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# The wizard's own strings moved into per-culture localisation files when
# Japanese was added, so asserting against the WiX source no longer proves
# anything a user sees. These assertions follow the text to where it now lives,
# and they run for **every** culture: an installer that signposts SNMPv3 in
# English and silently drops it in Japanese would be the same defect this file
# was written for, reintroduced one translation later.
WIX = ROOT / "packaging" / "wix"
CULTURES = ("en-us", "ja-jp")


def _loc(culture: str) -> dict[str, str]:
    from xml.etree import ElementTree
    ns = {"wxl": "http://wixtoolset.org/schemas/v4/wxl"}
    root = ElementTree.parse(WIX / f"{culture}.wxl").getroot()
    return {e.attrib["Id"]: e.attrib.get("Value", "") for e in root.findall("wxl:String", ns)}


@pytest.fixture(scope="module")
def wxs() -> str:
    return (ROOT / "packaging" / "wix" / "jt-snmpd.wxs").read_text(encoding="utf-8")


def test_the_completion_page_points_at_snmpv3(wxs: str):
    """The last screen of a graphical install, and the only one everybody
    reaches."""
    assert 'Id="WIXUI_EXITDIALOGOPTIONALTEXT"' in wxs
    block = wxs[wxs.index('Id="WIXUI_EXITDIALOGOPTIONALTEXT"'):]
    block = block[:block.index("/>")]
    assert "!(loc.JtExitDialogText)" in block, (
        "the completion text must come from a localisation file, or only the "
        "English installer signposts SNMPv3")
    for culture in CULTURES:
        text = _loc(culture)["JtExitDialogText"]
        assert "SNMPv3" in text, f"{culture}: the completion page never names SNMPv3"
        assert "user add" in text, (
            f"{culture}: naming the command is the point; a reader who is told a "
            "feature exists but not how to reach it is no better off")


def test_the_settings_page_says_v3_exists(wxs: str):
    """The page that asks who may query the host is where its absence is most
    likely to be read as 'not supported'.

    This assertion used to read the WiX source for the string "SNMPv3". After
    the strings moved into localisation files it kept passing -- on the comment
    above the control, not on anything rendered. A green test matching a comment
    is worse than no test, so it now resolves the control's text per culture.
    """
    dlg = wxs[wxs.index('<Dialog Id="JtSettingsDlg"'):]
    dlg = dlg[:dlg.index("</Dialog>")]
    assert "!(loc.JtV3Hint)" in dlg, "the settings page no longer renders the v3 hint"
    for culture in CULTURES:
        assert "SNMPv3" in _loc(culture)["JtV3Hint"], (
            f"{culture}: the settings page never names SNMPv3")


def test_the_installer_still_does_not_collect_a_passphrase(wxs: str):
    """The counterweight. Signposting must not turn into a v3 input field: the
    reason there is no field is that MSI properties reach the installer log and
    Event IDs 1033 and 11707."""
    dlg = wxs[wxs.index('<Dialog Id="JtSettingsDlg"'):]
    dlg = dlg[:dlg.index("</Dialog>")]
    props = {line.split('Property="')[1].split('"')[0]
             for line in dlg.splitlines() if 'Property="' in line}
    assert props == {"MANAGEMENTNETWORKS", "COMMUNITY", "KEEPMSSNMP"}, (
        f"the settings page collects {props}; a passphrase must never be an "
        "MSI property")


@pytest.mark.parametrize("name", ["README.md", "README_zh-TW.md"])
def test_the_readme_installation_section_explains_provisioning(name: str):
    text = (ROOT / name).read_text(encoding="utf-8")
    install = text[text.index("## Install") if "## Install" in text
                   else text.index("## 安裝"):]
    install = install[:install.index("## Paths") if "## Paths" in install
                      else install.index("## 路徑")]
    assert "user add" in install, (
        f"{name}: someone reading the installation section has to be able to "
        "find out how SNMPv3 is turned on")
    assert "1033" in install, (
        f"{name}: say why the installer does not ask, or the omission reads "
        "as an oversight and somebody will file it as one")


def test_the_project_page_explains_provisioning():
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    assert "user add" in html
    assert "1033" in html

def test_the_completion_page_does_not_promise_a_shortcut_that_is_not_there(wxs: str):
    """Written after the first draft of that text said the documentation link
    was in the Start menu folder. The MSI creates no shortcuts at all: the
    Shortcut table is empty, so the sentence was simply false, and it would have
    shipped on the one screen every graphical install ends on.

    Signposting is only worth adding if each signpost points at something. If a
    Start menu entry is ever added, this test starts allowing the claim."""
    block = wxs[wxs.index('Id="WIXUI_EXITDIALOGOPTIONALTEXT"'):]
    block = block[:block.index("/>")]
    if "Start menu" in block:
        assert "<Shortcut" in wxs, (
            "the completion page tells the reader to look in the Start menu, "
            "and the installer creates no shortcut for them to find")
