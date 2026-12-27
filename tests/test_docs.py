"""The documentation against the program and against the files of the repository.

Links between files must resolve, the example messages must have the keys the
program writes, and the tables must list what the program has.
"""

import json
from pathlib import Path
import re

import pytest

from . import program
from .conf_port import Conf

ROOT = program.ROOT
DOCUMENTS = sorted(
    path for path in [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md")] if path.name != "LICENSE"
)
HOW = (ROOT / "docs" / "how-it-works.md").read_text(encoding="utf-8")
SETUP = (ROOT / "docs" / "setup.md").read_text(encoding="utf-8")
TESTED = (ROOT / "docs" / "tested.md").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")

_LINK_RE = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)")
_IMAGE_RE = re.compile(r'(?:<img[^>]*\ssrc="([^"]+)"|!\[[^\]]*\]\(([^)\s]+)\))')


def _anchor(heading: str) -> str:
    """Return the anchor GitHub gives a heading."""
    text = re.sub(r"[`*_]", "", heading.strip().lower())
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def _anchors(text: str) -> set[str]:
    in_code = False
    anchors = set()
    for line in text.splitlines():
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code and line.startswith("#"):
            anchors.add(_anchor(line.lstrip("#")))
    return anchors


def _links(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    links = _LINK_RE.findall(text)
    links += [first or second for first, second in _IMAGE_RE.findall(text)]
    return links


def test_the_documents_exist() -> None:
    names = {path.relative_to(ROOT).as_posix() for path in DOCUMENTS}
    assert names == {
        "README.md",
        "CHANGELOG.md",
        "docs/how-it-works.md",
        "docs/setup.md",
        "docs/tested.md",
    }


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda path: path.name)
def test_links_to_files_resolve(path: Path) -> None:
    """Every link that is not to a web address leads to a file, and to a heading in it."""
    for link in _links(path):
        if re.match(r"[a-z]+:", link):
            assert link.startswith("https://"), link
            continue
        target, _, fragment = link.partition("#")
        file = (path.parent / target).resolve() if target else path
        assert file.exists(), f"{path.name}: {link} leads nowhere"
        assert ROOT in file.parents or file == ROOT, link
        if fragment:
            assert file.suffix == ".md", link
            assert fragment in _anchors(file.read_text(encoding="utf-8")), (
                f"{path.name}: no heading for {link}"
            )


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda path: path.name)
def test_each_contents_list_names_every_section(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    listed = set(re.findall(r"^- \[[^\]]+\]\(#([^)]+)\)$", text, re.MULTILINE))
    if not listed:
        return
    sections = {
        _anchor(line[3:])
        for line in text.splitlines()
        if line.startswith("## ") and line[3:] != "Contents"
    }
    assert listed == sections


def _example(name: str) -> dict:
    """Return the JSON of the example that follows a marker in how-it-works.md."""
    match = re.search(
        r"<!-- example: " + re.escape(name) + r" -->\n```json\n(.*?)\n```", HOW, re.DOTALL
    )
    assert match, name
    return json.loads(match.group(1))


def test_the_state_example_is_what_the_program_writes() -> None:
    """Same keys in the same order, and the same made-up values, as PostState gives."""
    assert _example("state") == json.loads(program.state_document())
    assert list(_example("state")) == list(json.loads(program.state_document()))


def test_the_gesture_examples_are_what_the_program_writes() -> None:
    raised = json.loads(program.gesture_document(raised=True))
    swipe = json.loads(program.gesture_document(raised=False))
    assert _example("gesture raise") == raised
    assert list(_example("gesture raise")) == list(raised)
    assert _example("gesture swipe") == swipe
    assert list(_example("gesture swipe")) == list(swipe)


def test_the_state_table_explains_every_key() -> None:
    section = HOW.split("## The state message")[1].split("\n## ")[0]
    explained = re.findall(r"^\| `([a-z_]+)` \|", section, re.MULTILINE)
    assert explained == list(json.loads(program.state_document()))
    for key in json.loads(program.body_detail()):
        assert "`" + key + "`" in section, key


def test_the_entity_table_is_the_programs() -> None:
    section = HOW.split("## Entities")[1].split("\n## ")[0]
    rows = re.findall(r"^\| ([A-Z][a-z ]+) \| `([a-z_.]+)` \| `([a-z_]+)` \|", section, re.M)
    declared = program.declared_entities()
    assert [(name, entity) for name, entity, _ in rows] == [
        (payload["name"], entity) for entity, payload in declared.items()
    ]
    for _, entity, value in rows:
        template = declared[entity].get("val_tpl", "event_type")
        assert value in template, entity
    for payload in declared.values():
        assert "`" + payload["uniq_id"] + "`" in section


def test_the_readme_table_is_the_programs() -> None:
    section = README.split("## What you get in Home Assistant")[1].split("\n## ")[0]
    assert re.findall(r"^\| `([a-z_.]+)` \|", section, re.M) == list(program.declared_entities())


def test_the_topic_table_is_the_programs() -> None:
    section = HOW.split("## Topics")[1].split("\n## ")[0]
    listed = set(re.findall(r"^\| `([a-z0-9_/]+)` \|", section, re.MULTILINE))
    topics = {message["topic"] for message in program.discovery()}
    topics |= {"kinect2ha/availability", "kinect2ha/state", "kinect2ha/gesture"}
    assert listed == topics


def test_the_removal_steps_clear_every_retained_topic() -> None:
    section = SETUP.split("## Removing it")[1]
    retained = {message["topic"] for message in program.discovery()}
    retained |= {"kinect2ha/availability", "kinect2ha/state"}
    listed = set(re.findall(r"^\s+((?:homeassistant|kinect2ha)/[a-z0-9_/]+)", section, re.M))
    assert listed == retained


def test_every_setting_the_documents_name_exists() -> None:
    """A word in backticks that looks like a config key is one the program reads."""
    keys = set(program.config_reads())
    suffixes = ("_ms", "_m", "_s", "_deg", "_frac", "_file", "_host", "_port", "_id", "_url")
    not_settings = (
        set(json.loads(program.state_document()))
        | set(json.loads(program.gesture_document()))
        | set(json.loads(program.body_detail()))
    )
    for path in DOCUMENTS:
        for word in re.findall(r"`([a-z][a-z0-9_]+)`", path.read_text(encoding="utf-8")):
            if word in keys or word in not_settings:
                continue
            assert not word.endswith(suffixes), f"{path.name}: {word} is not a setting"


def test_config_lines_in_the_documents_are_read_as_written() -> None:
    """The ini blocks of the setup guide go through the parser like the example config."""
    defaults = program.config_defaults()
    blocks = re.findall(r"```ini\n(.*?)```", SETUP, re.DOTALL)
    assert len(blocks) == 3
    for block in blocks:
        conf = Conf("\n".join(line.strip() for line in block.splitlines()))
        assert conf.keys()
        for key in conf.keys():
            assert key in defaults, key
            if defaults[key][0] in ("Num", "Int"):
                assert conf.num(key, -1.0) == conf.num(key, -2.0), key


def test_the_scheduled_task_runs_run_cmd() -> None:
    assert 'schtasks /Create /TN Kinect2Ha /TR "C:\\kinect2ha\\run.cmd" /SC ONLOGON' in SETUP
    assert (ROOT / "run.cmd").exists() and (ROOT / "build.cmd").exists()


def test_the_exit_codes_in_the_documents_are_the_programs() -> None:
    returns = set(re.findall(r"\breturn ([0-9]);", program._method("Main")))
    assert returns == {"0", "2", "3", "4"}
    section = HOW.split("## Files it writes and exit codes")[1]
    assert set(re.findall(r"^\| ([0-9]) \|", section, re.MULTILINE)) == returns
    for script, codes in (("build.cmd", {"1", "2", "3"}), ("run.cmd", {"1"})):
        text = (ROOT / script).read_text(encoding="utf-8")
        assert set(re.findall(r"exit /b ([0-9])", text)) == codes


def test_what_is_said_plainly() -> None:
    """The statements a reader must not miss are in the README."""
    for phrase in (
        "has not been run on a sensor",
        "not affiliated with, endorsed by or supported by Microsoft",
        "contains none of Microsoft's files",
        "https://www.microsoft.com/en-us/download/details.aspx?id=44561",
        "sends no images",
        "weren't super reliable",
        "keep\n  their last values and stay available",
        "joints_udp_host",
        "MQTT without TLS",
    ):
        assert phrase in README, phrase
    assert "has not been run on a sensor, and has not been\nbuilt against Microsoft's SDK" in TESTED
    assert "No successful raise is recorded" in TESTED
