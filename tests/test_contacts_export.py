"""Writing chosen people back out as a vCard. Fictional names and numbers only."""

from __future__ import annotations

import subprocess

import pytest

from datafactory.cli import main
from datafactory.sources import vcard

OLD_PHONE = """BEGIN:VCARD
VERSION:2.1
N:;Docmom;;;
FN:Docmom
TEL;CELL:202-555-0111
END:VCARD
BEGIN:VCARD
VERSION:2.1
N:Rivera;Alma;;;
FN:Alma Rivera
TEL;CELL:(202) 555-0122
END:VCARD
BEGIN:VCARD
VERSION:2.1
N:Stone;Bo;;;
FN:Bo Stone
TEL;CELL:2025550199
END:VCARD
"""

NEW_PHONE = """BEGIN:VCARD
VERSION:2.1
N:Rivera;Alma;;;
FN:Alma Rivera
TEL;WORK:+12025550122
TEL;HOME:+12025550133
EMAIL;HOME:alma@example.com
ORG:Example Clinic
NOTE;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Caf=C3=A9 on =
Fridays
PHOTO;ENCODING=BASE64;JPEG:AAAABBBBCCCCDDDDEEEEFFFFGGGGHHHHIIIIJJJJKKKKLLLLMMMMNNNNOOOOPPPP
 QQQQRRRRSSSSTTTTUUUUVVVVWWWWXXXXYYYYZZZZ

END:VCARD
"""


@pytest.fixture()
def exported(tmp_path, capsys):
    home, src = tmp_path / "home", tmp_path / "exports"
    src.mkdir()
    (src / "old.vcf").write_text(OLD_PHONE)
    (src / "new.vcf").write_text(NEW_PHONE)

    def run(*argv: str) -> str:
        main(["--home", str(home), *argv])
        return capsys.readouterr().out

    run("init")
    run("device", "add", "old", "--platform", "android", "--number", "+12025550100")
    run("device", "add", "new", "--platform", "android", "--number", "+12025550100")
    run("ingest", "vcard", str(src / "old.vcf"), "--device", "old")
    run("ingest", "vcard", str(src / "new.vcf"), "--device", "new")
    return run, tmp_path / "out.vcf"


def cards(path) -> dict[str, list[str]]:
    return {c.display_name: c.handles for c in vcard.parse(path, {}, "US")}


def test_only_the_chosen_people_are_written_with_everything_known_about_them(exported):
    run, out = exported
    shown = run("contacts", "export", str(out), "--pick", "alma", "--pick", "docmom=Dr. Avery",
                "--new", "Example Clinic=202-555-0150")
    assert cards(out) == {
        "Alma Rivera": ["+12025550122", "+12025550133", "alma@example.com"],
        "Dr. Avery": ["+12025550111"],
        "Example Clinic": ["+12025550150"],
    }
    text = out.read_text()
    assert "N:Avery;;;Dr.;" in text and "Docmom" not in text
    assert text.count("555-0122") + text.count("5550122") == 1  # the same number from two phones, written once
    assert "TEL;HOME:+12025550133" in text  # the label the phone gave it is kept
    assert "ORG:Example Clinic" in text and "Caf=C3=A9 on Fridays" in text
    photo = text.split("PHOTO;ENCODING=BASE64;JPEG:")[1].split("\n\n")[0].replace("\n ", "")
    assert photo == "AAAABBBBCCCCDDDDEEEEFFFFGGGGHHHHIIIIJJJJKKKKLLLLMMMMNNNNOOOOPPPPQQQQRRRRSSSSTTTTUUUUVVVVWWWWXXXXYYYYZZZZ"
    assert "Bo Stone" not in text
    assert out.stat().st_mode & 0o077 == 0
    # The default report is counts only: no name or number from the data.
    assert "alma: 1 person, 3 numbers or emails" in shown
    assert "Rivera" not in shown and "5550122" not in shown and "Avery" not in shown


def test_show_lists_matches_and_digits_pick_by_number(exported):
    run, out = exported
    shown = run("contacts", "export", str(out), "--pick", "0199", "--show")
    assert "Bo Stone: +12025550199" in shown
    assert list(cards(out)) == ["Bo Stone"]


def test_a_shared_work_line_goes_on_the_business_card_only(exported):
    run, out = exported
    run("contacts", "export", str(out), "--pick", "alma", "--new", "Example Clinic=(202) 555-0133")
    assert cards(out) == {
        "Alma Rivera": ["+12025550122", "alma@example.com"],
        "Example Clinic": ["+12025550133"],
    }


def test_refuses_to_write_inside_a_git_repository(exported, tmp_path):
    run, _ = exported
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    with pytest.raises(SystemExit, match="git repository"):
        run("contacts", "export", str(repo / "out.vcf"), "--pick", "alma")
    assert not (repo / "out.vcf").exists()
