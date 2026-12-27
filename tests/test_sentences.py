"""Sentence view: splitting, removing, master notes."""
from __future__ import annotations

import pytest

from learningmd import sentences as S


def split(t):
    return [t[a:b] for a, b in S.split_sentences(t)]


def drop(src, text):
    unit = next(u for u in S.split_units(src) if u.md == text)
    return S.remove_unit(src, unit)


@pytest.mark.parametrize("text, expected", [
    ("One. Two! Three? Four", ["One.", "Two!", "Three?", "Four"]),
    ("Use MySQL 8.0 now. See Dr. Smith, e.g. Monday. Done.",
     ["Use MySQL 8.0 now.", "See Dr. Smith, e.g. Monday.", "Done."]),
    ("By J. Smith. See No. 5 and Fig. 2. I said no. Then left.",
     ["By J. Smith.", "See No. 5 and Fig. 2.", "I said no.", "Then left."]),
    ("Run `a. B` or [x. Y](z.md). **Bold. Still bold.** End.",
     ["Run `a. B` or [x. Y](z.md).", "**Bold. Still bold.**", "End."]),
    ('He said "Go." Then left.[^1] Next.', ['He said "Go."', "Then left.[^1]", "Next."]),
    ("Wait... and see. **Note.** More.", ["Wait... and see.", "**Note.**", "More."]),
    ("一。二！三", ["一。", "二！", "三"]),
])
def test_split_sentences(text, expected):
    assert split(text) == expected


def test_remove_from_paragraphs():
    src = "# T\n\nA one. B\ntwo. C three.\n\nNext.\n"
    assert drop(src, "A one.") == "# T\n\nB\ntwo. C three.\n\nNext.\n"
    assert drop(src, "B\ntwo.") == "# T\n\nA one. C three.\n\nNext.\n"
    assert drop(src, "C three.") == "# T\n\nA one. B\ntwo.\n\nNext.\n"
    assert drop(src, "Next.") == "# T\n\nA one. B\ntwo. C three.\n\n"
    assert drop(src, "# T") == "A one. B\ntwo. C three.\n\nNext.\n"
    # neighbours must not be joined into one paragraph
    assert drop("One.\n# H\nTwo.\n", "# H") == "One.\n\nTwo.\n"


def test_remove_from_lists_and_quotes():
    src = "- Ant. Bee.\n- C.\n    - D.\n- [ ] Eel. Fox.\n"
    assert drop(src, "Ant.") == "- Bee.\n- C.\n    - D.\n- [ ] Eel. Fox.\n"
    assert drop(src, "Eel.") == "- Ant. Bee.\n- C.\n    - D.\n- [ ] Fox.\n"
    assert drop(src, "D.") == "- Ant. Bee.\n- C.\n- [ ] Eel. Fox.\n"
    assert drop(src, "C.") == "- Ant. Bee.\n- \n    - D.\n- [ ] Eel. Fox.\n"
    quote = "> A one. B\n> two. C.\n"
    assert drop(quote, "B\ntwo.") == "> A one. C.\n"


def test_blocks_are_kept_whole():
    code = "```py\na. B. C.\n```"
    table = "| A. B. | C |\n|---|---|\n| 1. | 2 |"
    src = f"Hi.\n\n{code}\n\n{table}\n\nBye.[^1]\n\n[^1]: Note one. Two.\n"
    assert [u.md for u in S.split_units(src)] == ["Hi.", code, table, "Bye.[^1]", "Note one.", "Two."]
    assert drop(src, code) == src.replace(code + "\n\n", "")
    assert drop(src, table) == src.replace(table + "\n\n", "")


def test_removing_everything_leaves_nothing():
    src = "# T\n\nA. B.\n\n- C.\n  - D. E.\n\n> F.\n\n---\n\n| a |\n|---|\n| b |\n\nG"
    for _ in range(50):
        units = S.split_units(src)
        if not units:
            break
        src = S.remove_unit(src, units[0])
    assert src.strip(" \n-") == ""


def test_master_notes(tmp_path):
    note = tmp_path / "Ch" / "a.md"
    note.parent.mkdir()
    assert S.add_to_master(note, "First.")
    assert not S.add_to_master(note, "First.")
    master = note.parent / "Master Notes.md"
    master.write_text(master.read_text(encoding="utf-8").rstrip(), encoding="utf-8")
    assert S.add_to_master(note, "Ünicode ![i](_assets/a.png).")
    assert master.read_text(encoding="utf-8") == (
        "# Master Notes\n\nFirst.\n\nÜnicode ![i](_assets/a.png).\n")
    assert S.is_master(master) and not S.is_master(note)
