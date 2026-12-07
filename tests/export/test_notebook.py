"""``barid notebook``: a field notebook per building, written by Relate's Markdown codec, and read back.

The committed stores are only ever opened read-only; the way back writes a copy in a temporary folder.
The vault is read back through the same codec, so the tests check the notes as files (what Obsidian
shows) and as a graph (what the codec makes of them).
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate
import yaml
from typer.testing import CliRunner

from barid.agent.memory import recall
from barid.catalog import Catalog
from barid.cli import app
from barid.export.notebook import (
    FIELD_NOTE,
    FIELDS,
    LINKS,
    NotebookError,
    VaultReport,
    export_store,
    import_field_notes,
    note_name,
    read_building,
    read_field_notes,
)

REPO = Path(__file__).resolve().parents[2]
CAMPUS = REPO / "stores" / "qa-doh-campus.rl"
HOTEL = REPO / "stores" / "qa-doh-hotel.rl"
QUERIES = REPO / "queries"
ADM = "QA-DOH-ADM"
CARD = "C-ahu_cooling_on_weekend:ADM-AHU-1:20261003T0700"
"""An open card on the administration building's AHU-1 in the committed campus store."""
RECORDED = dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.UTC)

pytestmark = [
    pytest.mark.cli,
    pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed"),
    pytest.mark.skipif(not CAMPUS.exists() or not HOTEL.exists(), reason="the site stores are not built"),
]

MARKDOWN_KEYS = {"type"}
"""What the codec adds to a note's front matter: the note's label."""
COMMON = {"id", "name", "building", "floor", "open_findings", "aliases", "simulated"}
"""What every note may carry besides its label's allow-list and its links."""
PERSONAL = re.compile(
    r"guest|booking|confirmation|passport|email|phone|nationality|birth|payment|card_last|organiser|contact",
    re.IGNORECASE,
)
FENCE = re.compile(r"```.*?```", re.DOTALL)
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")


class _Yaml12(yaml.SafeLoader):
    """PyYAML's safe loader with YAML 1.2's booleans, as Obsidian and the codec read front matter.

    YAML 1.1 reads the key ``ON`` (a finding's link to its unit) as the boolean true; in 1.2 only
    ``true`` and ``false`` are booleans.
    """


_BOOL = "tag:yaml.org,2002:bool"
_Yaml12.yaml_implicit_resolvers = {
    first: [(tag, rx) for tag, rx in resolvers if tag != _BOOL]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Yaml12.add_implicit_resolver(_BOOL, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))


def _front(path: Path) -> tuple[dict[str, Any], str]:
    """A note's front matter and its body."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    head, _, body = text[4:].partition("\n---\n")
    loader = _Yaml12(head)
    try:
        return loader.get_single_data() or {}, body
    finally:
        loader.dispose()


def _notes(vault: Path) -> Iterator[Path]:
    """Every note of the vault (not the codec's state, Obsidian's settings, or the folder indexes)."""
    for path in sorted(vault.rglob("*.md")):
        relative = path.relative_to(vault)
        if relative.parts[0].startswith(".") or path.name in {"index.md", "log.md"}:
            continue
        yield path


@pytest.fixture(scope="module")
def vaults(tmp_path_factory: pytest.TempPathFactory) -> dict[str, VaultReport]:
    out = tmp_path_factory.mktemp("notebooks")
    reports = export_store(CAMPUS, out / "campus") + export_store(HOTEL, out / "hotel")
    return {r.building: r for r in reports}


@pytest.fixture
def adm(vaults: dict[str, VaultReport], tmp_path: Path) -> Path:
    """A fresh copy of the administration building's vault, for a technician to write in."""
    vault = tmp_path / ADM
    shutil.copytree(vaults[ADM].path, vault)
    return vault


@pytest.fixture
def campus(tmp_path: Path) -> Path:
    copy = tmp_path / "campus.rl"
    shutil.copyfile(CAMPUS, copy)
    return copy


# --------------------------------------------------------------------------- the export


def test_one_vault_per_building_with_a_note_per_place_unit_and_open_finding(
    vaults: dict[str, VaultReport],
) -> None:
    assert set(vaults) == {"QA-DOH-ADM", "QA-DOH-ENG", "QA-DOH-LH", "QA-DOH-LIB", "QA-DOH-HTL"}
    for building, report in vaults.items():
        db = relate.connect(str(CAMPUS if building != "QA-DOH-HTL" else HOTEL), read_only=True)
        try:
            b = read_building(db, building, store="x")
            floors = db.execute(
                "MATCH (:Building {id: $b})-[:HAS_FLOOR]->(f:Floor) RETURN count(f) AS n", {"b": building}
            ).fetchall()[0]["n"]
        finally:
            db.close()
        assert report.notes["Building"] == 1 and report.notes["Floor"] == floors
        assert report.open_findings == len(b.of("Fault", "DataGap"))
        assert report.open_findings == report.notes["Fault"] + report.notes["DataGap"]
        assert all(f.props["status"] == "open" for f in b.of("Fault", "DataGap"))
        for label, n in report.notes.items():
            assert len(list((report.path / label).glob("*.md"))) - 1 == n  # and the folder's index.md
    hotel = vaults["QA-DOH-HTL"].notes
    assert hotel["GuestRoom"] == 300 and hotel["Fault"] == 100


def test_every_link_target_exists(vaults: dict[str, VaultReport]) -> None:
    for report in vaults.values():
        vault = report.path
        names = {p.stem for p in vault.rglob("*.md") if not p.relative_to(vault).parts[0].startswith(".")}
        checked = 0
        for path in vault.rglob("*.md"):
            if path.relative_to(vault).parts[0].startswith("."):
                continue
            for link in WIKILINK.findall(FENCE.sub("", path.read_text(encoding="utf-8"))):
                target = link.strip()
                exists = (vault / f"{target}.md").is_file() if "/" in target else target in names
                assert exists, f"{path.relative_to(vault)} links [[{target}]], which is no note"
                checked += 1
        assert checked > report.links


def test_names_are_ids_and_notes_carry_only_the_allow_list(vaults: dict[str, VaultReport]) -> None:
    links = {str(rel) for rel in LINKS}
    for report in vaults.values():
        folders = {p.name for p in report.path.iterdir() if p.is_dir() and not p.name.startswith(".")}
        assert folders <= set(FIELDS)
        for path in _notes(report.path):
            front, _ = _front(path)
            if path.parent == report.path:
                assert path.name == "Start.md"
                continue
            label = path.parent.name
            assert front["name"] == note_name(front["id"]) == path.stem
            assert front["building"] == report.building
            extra = set(front) - COMMON - MARKDOWN_KEYS - set(FIELDS[label]) - links
            assert not extra, f"{path.relative_to(report.path)} carries {sorted(extra)}"
            assert "title" not in front  # the 1.4 key rule: a title can be filed in place of the key
            assert "" not in front.values()  # in 1.4 it would block a body section of that name


def test_nothing_of_a_guest_or_a_booking_reaches_the_hotel_vault(vaults: dict[str, VaultReport]) -> None:
    vault = vaults["QA-DOH-HTL"].path
    assert not {"RoomStay", "Event"} & {p.name for p in vault.iterdir()}
    for path in _notes(vault):
        front, body = _front(path)
        assert not [key for key in front if PERSONAL.search(key)], path
        assert "RoomStay" not in body and "IN_ROOM" not in body and "BOOKS" not in body
    room, _ = _front(vault / "GuestRoom" / "HTL-R301.md")
    assert set(room) <= COMMON | MARKDOWN_KEYS | set(FIELDS["GuestRoom"]), room
    assert "simulated" not in room  # the building's note says so, once


def test_the_codec_reads_the_vault_back_as_the_buildings_own_subgraph(vaults: dict[str, VaultReport]) -> None:
    """Every front-matter link is a relationship: the vault, opened by Relate, holds the store's links."""
    db = relate.connect(str(CAMPUS), read_only=True)
    try:
        b = read_building(db, ADM, store="x")
    finally:
        db.close()
    vault = relate.connect(str(vaults[ADM].path), read_only=True)
    try:
        rows = vault.execute("MATCH (a)-[r]->(c) RETURN a.id AS a, type(r) AS t, c.id AS c").fetchall()
        start = vault.execute("MATCH (s:Vault {name: 'Start'}) RETURN s.building AS b, s.tz AS tz").fetchall()
        chain = vault.execute(
            "MATCH (f:Fault)-[:ON]->(u:AHU)-[:FEEDS]->(:VAV)-[:SERVES]->(:Zone)-[:HAS_ROOM]->(r:Room), "
            "(f)-[:DETECTED_BY]->(rule:Rule), (card:InboxItem)-[:RAISED_FOR]->(f) "
            "RETURN DISTINCT u.id AS unit, rule.id AS rule, card.id AS card"
        ).fetchall()
    finally:
        vault.close()
    assert {(r["a"], r["t"], r["c"]) for r in rows} == {(s, t, d) for t, s, d in b.links}
    assert [dict(r) for r in start] == [{"b": ADM, "tz": "Asia/Qatar"}]
    assert {(r["unit"], r["card"]) for r in chain} == {("ADM-AHU-1", CARD)}


def test_the_start_page_ranks_the_open_findings_and_shows_the_form(vaults: dict[str, VaultReport]) -> None:
    report = vaults["QA-DOH-ENG"]
    front, body = _front(report.path / "Start.md")
    assert front["name"] == "Start" and front["building"] == "QA-DOH-ENG"
    assert front["open_findings"] == report.open_findings == 2
    assert f"## Open findings ({report.open_findings}), most severe first" in body
    assert "[[Building/QA-DOH-ENG]]" in body and f"folder named `{FIELD_NOTE}`" in body
    assert "Simulated data." in body
    settings = json.loads((report.path / ".obsidian" / "app.json").read_text(encoding="utf-8"))
    assert settings["newLinkFormat"] == "absolute"


def test_an_existing_vault_is_never_written_over_unasked(
    vaults: dict[str, VaultReport], tmp_path: Path
) -> None:
    out = vaults[ADM].path.parent
    with pytest.raises(NotebookError, match="exists"):
        export_store(CAMPUS, out, buildings=[ADM])
    (tmp_path / ADM).mkdir()
    (tmp_path / ADM / "mine.txt").write_text("not a vault", encoding="utf-8")
    with pytest.raises(NotebookError, match="not a notebook vault"):
        export_store(CAMPUS, tmp_path, buildings=[ADM], replace=True)
    assert (tmp_path / ADM / "mine.txt").is_file()


# --------------------------------------------------------------------------- the way back


def _write(vault: Path, relative: str, text: str) -> None:
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


WEEKEND = """---
ABOUT:
  - "[[AHU/ADM-AHU-1]]"
at: 2026-12-07T09:30:00+03:00
---

Weekend schedule was overridden by hand at the panel. Reset it.
"""


def _notes(store: Path) -> dict[str, dict[str, Any]]:
    db = relate.connect(str(store), read_only=True)
    try:
        rows = db.execute(
            "MATCH (f:Feedback)-[:ABOUT]->(x) OPTIONAL MATCH (f)-[:SUPERSEDES]->(old) "
            "RETURN f.id AS id, f.kind AS kind, f.text AS text, x.id AS about, f.scope AS scope, "
            "f.by_role AS role, toString(f.valid_from) AS valid_from, toString(f.review_at) AS review_at, "
            "f.closed_reason AS closed, f.source_command AS source, old.id AS supersedes"
        ).fetchall()
    finally:
        db.close()
    return {r["id"]: dict(r) for r in rows}


@functools.cache
def _shipped() -> frozenset[str]:
    """The notes the committed campus store already holds (its standing note): not the import's."""
    return frozenset(_notes(CAMPUS))


def _feedback(store: Path) -> dict[str, dict[str, Any]]:
    """The notes an import wrote into a copy of the campus store."""
    return {key: row for key, row in _notes(store).items() if key not in _shipped()}


def _failed_checks(store: Path) -> dict[str, int]:
    db = relate.connect(str(store), read_only=True)
    try:
        counts = {
            q.id: len(db.execute(q.statement).fetchall()) for q in Catalog.load(QUERIES).of_kind("checks")
        }
    finally:
        db.close()
    return {check: n for check, n in counts.items() if n}


def test_a_technicians_note_lands_as_a_note_about_the_unit(adm: Path, campus: Path) -> None:
    _write(adm, f"{FIELD_NOTE}/2026-12-07 weekend run.md", WEEKEND)
    found = read_field_notes(adm)
    assert found.building == ADM and not found.refused
    (note,) = found.notes
    assert (note.about_label, note.about, note.scope, note.role) == ("AHU", "ADM-AHU-1", "unit", "technician")

    report = import_field_notes(found, campus, recorded_at=RECORDED)
    assert [n.id for n in report.new] == [note.id] and not report.superseded
    stored = _feedback(campus)[note.id]
    assert stored == {
        "id": note.id, "kind": "note", "about": "ADM-AHU-1", "scope": "unit", "role": "technician",
        "text": "Weekend schedule was overridden by hand at the panel. Reset it.",
        "valid_from": "2026-12-07T09:30:00+03:00", "review_at": "2027-01-06", "closed": None,
        "source": f"notebook:{ADM}/{FIELD_NOTE}/2026-12-07 weekend run", "supersedes": None,
    }  # fmt: skip
    assert _failed_checks(campus) == {}

    db = relate.connect(str(campus), read_only=True)
    try:
        memory = recall(db, Catalog.load(QUERIES), CARD, at=dt.datetime(2026, 12, 8, tzinfo=dt.UTC))
    finally:
        db.close()
    assert note.id in memory.note_ids and not memory.suppressed  # a note informs the card, never hides it


def test_a_field_notes_section_lands_on_its_own_note(adm: Path, campus: Path) -> None:
    zone = adm / "Zone" / "ADM-L0-Z1.md"
    zone.write_text(zone.read_text(encoding="utf-8") + "\n## field_notes\n\nDiffuser 3 rattles.\n", "utf-8")
    (note,) = read_field_notes(adm).notes
    assert (note.source, note.about, note.scope) == ("Zone/ADM-L0-Z1#field_notes", "ADM-L0-Z1", "zone")
    import_field_notes(read_field_notes(adm), campus, recorded_at=RECORDED)
    assert _feedback(campus)[note.id]["text"] == "Diffuser 3 rattles."
    assert _failed_checks(campus) == {}


def test_importing_again_changes_nothing_and_an_edit_supersedes(adm: Path, campus: Path) -> None:
    path = adm / FIELD_NOTE / "weekend.md"
    _write(adm, f"{FIELD_NOTE}/weekend.md", WEEKEND)
    first = import_field_notes(read_field_notes(adm), campus, recorded_at=RECORDED)
    again = import_field_notes(read_field_notes(adm), campus, recorded_at=RECORDED + dt.timedelta(hours=1))
    assert len(first.new) == 1 and not again.new and len(again.unchanged) == 1
    assert len(_feedback(campus)) == 1

    path.write_text(WEEKEND.replace("Reset it.", "Reset it and locked the panel."), encoding="utf-8")
    edited = import_field_notes(read_field_notes(adm), campus, recorded_at=RECORDED + dt.timedelta(hours=2))
    (new,) = edited.new
    assert edited.superseded == [(new.id, first.new[0].id)]
    stored = _feedback(campus)
    assert (
        stored[first.new[0].id]["closed"] == "superseded" and stored[new.id]["supersedes"] == first.new[0].id
    )
    assert _failed_checks(campus) == {}


@pytest.mark.parametrize(
    ("front", "body", "reason"),
    [
        ('ABOUT:\n  - "[[Room/ADM-R001]]"', "Too cold.", "link a unit, a zone or the building"),
        ('ABOUT:\n  - "[[AHU/ADM-AHU-1]]"\nrole: Ahmed', "Checked.", "never a name"),
        ('ABOUT:\n  - "[[AHU/ADM-AHU-1]]"', "", "has no text"),
        ('ABOUT:\n  - "[[AHU/ADM-AHU-1]]"\n  - "[[Zone/ADM-L0-Z1]]"', "Both.", "exactly one"),
        ('ABOUT:\n  - "[[AHU/NO-SUCH-AHU]]"', "Ghost.", "exactly one exported note"),
        ('ABOUT:\n  - "[[AHU/ADM-AHU-1]]"\nat: 2026-12-07\nreview_at: 2026-12-01', "Old.", "after the note"),
        ('ABOUT:\n  - "[[AHU/ADM-AHU-1]]"\nat: soon', "Later.", "is not a date"),
    ],
)
def test_a_note_that_cannot_land_is_refused_with_its_reason(
    adm: Path, front: str, body: str, reason: str
) -> None:
    _write(adm, f"{FIELD_NOTE}/note.md", f"---\n{front}\n---\n\n{body}\n")
    found = read_field_notes(adm)
    assert not found.notes
    (refused,) = found.refused
    assert refused.source == f"{FIELD_NOTE}/note" and reason in refused.reason


def test_the_committed_stores_and_other_buildings_are_refused(adm: Path, tmp_path: Path) -> None:
    _write(adm, f"{FIELD_NOTE}/weekend.md", WEEKEND)
    found = read_field_notes(adm)
    with pytest.raises(NotebookError, match="committed store"):
        import_field_notes(found, CAMPUS, recorded_at=RECORDED)
    hotel = tmp_path / "hotel.rl"
    shutil.copyfile(HOTEL, hotel)
    with pytest.raises(NotebookError, match="holds no building"):
        import_field_notes(found, hotel, recorded_at=RECORDED)
    with pytest.raises(NotebookError, match="not a Relate Markdown vault"):
        read_field_notes(tmp_path)


# --------------------------------------------------------------------------- the commands


def test_the_commands_export_and_import(tmp_path: Path, campus: Path) -> None:
    runner = CliRunner()
    out = tmp_path / "notebooks"
    exported = runner.invoke(app, ["notebook", "qa-doh-campus", "--out", str(out), "--building", ADM])
    assert exported.exit_code == 0, exported.output
    assert f"{ADM} " in exported.output and "notes (" in exported.output and "Start.md" in exported.output
    _write(out / ADM, f"{FIELD_NOTE}/weekend.md", WEEKEND)
    imported = runner.invoke(
        app, ["notebook-import", str(out / ADM), "--into", str(campus), "--at", "2026-12-07T15:00:00+03:00"]
    )
    assert imported.exit_code == 0, imported.output
    said = " ".join(imported.output.split())  # the terminal wraps the store's long path
    assert "1 new, 0 unchanged, 0 superseding an earlier version, 0 refused" in said
    assert "-> AHU ADM-AHU-1 (unit), by the technician" in said
    again = runner.invoke(app, ["notebook", "qa-doh-campus", "--out", str(out), "--building", ADM])
    assert again.exit_code == 1 and "pass --replace" in again.output
