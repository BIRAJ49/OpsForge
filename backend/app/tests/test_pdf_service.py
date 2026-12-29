import re

from app.services.pdf_service import Block, build_pdf

SENTENCE = (
    "A small shop where people order bread online and pick it up in the morning. "
)


def read_pdf(pdf: bytes) -> list[list[str]]:
    """The lines on every page, after a check that the index leads to the right places."""
    index = int(re.search(rb"startxref\n(\d+)\n%%EOF\n$", pdf)[1])
    assert pdf[index:].startswith(b"xref\n")
    positions = re.findall(rb"^(\d{10}) 00000 n $", pdf[index:], re.MULTILINE)
    for number, position in enumerate(positions, start=1):
        assert pdf[int(position) :].startswith(b"%d 0 obj\n" % number)
    pages = []
    for length, page in re.findall(
        rb"/Length (\d+) >>\nstream\n(.*?)\nendstream", pdf, re.DOTALL
    ):
        assert len(page) == int(length)
        lines = re.findall(rb" Td \((.*)\) Tj ET$", page, re.MULTILINE)
        pages.append([line.decode("cp1252") for line in lines])
    assert b"/Count %d >>" % len(pages) in pdf
    return pages


def test_long_texts_continue_on_the_next_page():
    first, second = read_pdf(
        build_pdf("Shop", [Block("Shop", "title"), Block(SENTENCE * 90)])
    )
    assert first[0] == "Shop"
    assert " ".join(first[1:] + second) == (SENTENCE * 90).strip()


def test_a_heading_stays_with_its_text():
    for lines in range(44, 50):
        blocks = [Block("line", "code")] * lines
        blocks += [Block("Steps", "heading"), Block("First", mark="1.")]
        page = next(
            page for page in read_pdf(build_pdf("Shop", blocks)) if "Steps" in page
        )
        assert page[-3:] == ["Steps", "1.", "First"]


def test_special_characters_and_words_longer_than_a_line():
    blocks = [Block("Café (50 €) C:\\temp नेपाली"), Block("x" * 150, "code")]
    assert read_pdf(build_pdf("Shop", blocks)) == [
        ["Café \\(50 €\\) C:\\\\temp ??????", "x" * 60, "x" * 60, "x" * 30]
    ]


def test_the_download_contains_the_whole_plan(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    description = SENTENCE * 4
    created = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "bread-shop",
            "description": description,
            "app_type": "backend",
            "stack": "React + FastAPI",
            "deployment_type": "gitops",
            "environment": "dev",
        },
    )
    project = created.json()["data"]["id"]
    assert client.post(f"/api/projects/{project}/generate", headers=headers).is_success
    files = client.get(f"/api/projects/{project}/generated-files", headers=headers)
    response = client.get(f"/api/projects/{project}/download/pdf", headers=headers)
    assert response.headers["content-type"] == "application/pdf"
    lines = [line for page in read_pdf(response.content) for line in page]
    assert lines[0] == "Bread Shop"
    assert description.strip() in " ".join(lines)
    assert {
        "Stack: React + FastAPI",
        "Deployment: gitops",
        "Environment: dev",
        "Features",
        "Architecture",
        "Tools",
        "Steps",
        "Files",
        *(file["file_path"] for file in files.json()["data"]),
    } <= set(lines)
