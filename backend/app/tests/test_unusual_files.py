"""Files in a repository that are broken, or that would take far too much memory."""

import io
import tracemalloc
import zipfile

import pytest
from fastapi import HTTPException

from app.services.python_settings_service import settings_variables
from app.services.source_files import read_json, read_toml
from app.services.upload_service import INVALID_ZIP, extract_zip_archive
from app.tests.sample_repositories import analyze

SERVER = '{"dependencies": {"express": "4.19.2"}, "scripts": {"start": "node app.js"}'
FASTAPI = {
    "requirements.txt": "fastapi==0.115.0\nuvicorn==0.34.0\n",
    "main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
}


def nested(levels: int) -> str:
    return '{"a": ' + "[" * levels + "]" * levels + "}"


@pytest.mark.parametrize(
    "text",
    [
        nested(100),
        "[" * 101,
        '{"a": ' + "9" * 5000 + "}",
        # Half of a character, which no database can save.
        '{"start": "\\ud800"}',
        '{"start": "node a\\u0000"}',
        '{"start": "node',
        "[1]",
        "",
    ],
)
def test_json_that_cannot_be_used_counts_as_empty(tmp_path, text):
    path = tmp_path / "package.json"
    path.write_text(text)
    assert read_json(path) == {}


@pytest.mark.parametrize(
    ("text", "value"),
    [
        (nested(1), []),
        ('{"a": "' + "[" * 500 + '"}', "[" * 500),
        ('{"a": "\\"' + "{" * 500 + '"}', '"' + "{" * 500),
        ('{"a": "\\ud83d\\ude80"}', "\N{ROCKET}"),
        ('{"a": "\\\\u0000"}', r"\u0000"),
        ('{"a": "b\0c"}', "bc"),
    ],
)
def test_ordinary_json_is_read(tmp_path, text, value):
    path = tmp_path / "package.json"
    path.write_text(text)
    assert read_json(path) == {"a": value}


def test_json_with_many_short_lists_is_read(tmp_path):
    path = tmp_path / "package.json"
    path.write_text('{"a": [' + "[1]," * 200 + "[1]]}")
    assert len(read_json(path)["a"]) == 201


@pytest.mark.parametrize(
    "text",
    [
        ".".join("a" * 100) + " = 1",
        ".".join(['"a"'] * 100) + " = 1",
        " . ".join(["'a'"] * 100) + " = 1",
        "[" + ".".join("a" * 100) + "]",
        'a = {b = """\n""", ' + ".".join("c" * 100) + " = 1}",
        "a = " + "[" * 5000,
        "a = " + "9" * 5000,
        'a = "\\u0000"',
        "a = ",
    ],
)
def test_toml_that_cannot_be_used_counts_as_empty(tmp_path, text):
    path = tmp_path / "pyproject.toml"
    path.write_text(text)
    assert read_toml(path) == {}


@pytest.mark.parametrize(
    "text",
    [
        "tool = [1]",
        'project = "shop"',
        "[project]\nrequires-python = 3",
        "[tool]\npoetry = 1",
        ".".join("a" * 100) + " = 1",
    ],
)
def test_an_unusual_pyproject_does_not_stop_the_analysis(tmp_path, text):
    analysis = analyze(tmp_path, {**FASTAPI, "pyproject.toml": text})
    assert analysis.detected_stack == ["FastAPI"]


def test_an_unusual_package_json_does_not_stop_the_analysis(tmp_path):
    files = {**FASTAPI, "web/package.json": SERVER + f', "deep": {nested(5000)}}}'}
    assert analyze(tmp_path, files).detected_stack == ["FastAPI"]


@pytest.mark.parametrize("parent", ["A", "BaseSettings"])
def test_many_classes_with_one_name_need_little_memory(parent):
    first = "from pydantic_settings import BaseSettings\nclass A(BaseSettings):\n"
    text = first + "    key: str\n" + f"class A({parent}):\n    port: int\n" * 2000
    tracemalloc.start()
    try:
        found = settings_variables([text])
        needed = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert found == {"KEY": True, "PORT": True}
    assert needed < 10_000_000


def zipped(names: list[str], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w", method) as archive:
        for name in names:
            archive.writestr(name, "print(1)\n" * 50)
    return content.getvalue()


@pytest.mark.parametrize(
    "content",
    [
        zipped(["main.py"], zipfile.ZIP_BZIP2),
        zipped(["main.py"], zipfile.ZIP_LZMA),
        zipped(["app", "app/main.py"]),
        zipped(["app/main.py", "app"]),
        # A name that is no text.
        zipped(["\u00e4.py"]).replace("\u00e4".encode(), b"\xff\xff"),
    ],
)
def test_a_zip_that_cannot_be_unpacked_safely_is_refused(tmp_path, content):
    path = tmp_path / "source.zip"
    path.write_bytes(content)
    with pytest.raises(HTTPException) as refused:
        extract_zip_archive(path, tmp_path)
    assert refused.value.status_code == 400
    assert refused.value.detail == INVALID_ZIP


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_an_ordinary_zip_is_unpacked(tmp_path, method):
    path = tmp_path / "source.zip"
    path.write_bytes(zipped(["app/main.py"], method))
    folder, details = extract_zip_archive(path, tmp_path)
    assert (folder / "app/main.py").read_text().startswith("print(1)")
    assert details["file_count"] == 1
