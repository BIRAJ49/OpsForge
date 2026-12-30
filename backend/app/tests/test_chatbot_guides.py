"""The guides that OpsMind can look things up in, and their review."""

import pytest

from app.services.chatbot.knowledge import guides
from app.services.chatbot.knowledge.index import search

LONGEST = 1200  # Three guides have to fit into the question for the model.


@pytest.fixture
def output(tmp_path, monkeypatch):
    monkeypatch.setenv("OPSMIND_KNOWLEDGE_OUTPUT_ROOT", str(tmp_path.resolve()))
    return tmp_path


@pytest.fixture
def answers(monkeypatch):
    """Answers the questions of the review, and remembers how many there were."""
    asked = []

    def answer_with(reply):
        def ask(question):
            asked.append(question)
            return reply(len(asked)) if callable(reply) else reply

        monkeypatch.setattr("builtins.input", ask)
        return asked

    return answer_with


def test_every_guide_is_valid_and_short():
    documents = guides.read_guides()
    assert len(documents) >= 20
    assert len({guide.title for guide in documents}) == len(documents)
    assert max(len(guide.content) for guide in documents) <= LONGEST


@pytest.mark.parametrize(
    ("question", "guide"),
    [
        ("Why does my pod keep restarting?", "crash-loop"),
        ("ImagePullBackOff on my backend", "image-pull"),
        ("my pod is stuck in pending", "pending-pod"),
        ("container was OOMKilled", "out-of-memory"),
        ("readiness probe failed connection refused", "probe-failed"),
        ("permission denied when writing a file", "permission-denied"),
        ("CreateContainerConfigError", "missing-settings"),
        ("app cannot connect to the postgres database", "database-connection"),
        ("website shows 502 bad gateway", "ingress-errors"),
        ("hpa shows unknown", "autoscaler-unknown"),
        ("github actions cannot push the image to ghcr", "ci-publish"),
        ("argo cd says OutOfSync", "gitops-drift"),
        ("application is degraded but synced", "gitops-degraded"),
        ("how do I upload a zip project", "opsforge-create"),
        ("how can I push the generated files to github", "opsforge-push"),
        ("how do I deploy my project", "opsforge-deploy"),
        ("how to rollback to the previous version", "opsforge-rollback"),
        ("where can I see the logs of my project", "opsforge-monitoring"),
        ("docker build fails with COPY failed", "docker-build"),
    ],
)
def test_question_finds_its_guide(question, guide, reviewed_index):
    matches, _ = search(reviewed_index, question, top_k=3)
    assert guide in [match["document_id"] for match in matches]


@pytest.fixture(scope="module")
def reviewed_index(tmp_path_factory):
    folder = tmp_path_factory.mktemp("guides")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("OPSMIND_KNOWLEDGE_OUTPUT_ROOT", str(folder.resolve()))
        patch.setattr("builtins.input", lambda _: "y")
        guides.review("test-reviewer")
    return folder / guides.INDEX


def test_only_a_yes_approves_and_is_remembered(output, answers, capsys):
    asked = answers(lambda number: "yes" if number == 1 else "")
    guides.main(["--reviewer", "test-reviewer"])
    total = len(guides.read_guides())
    assert len(asked) == total
    assert "1 guides approved" in capsys.readouterr().out

    # The approved guide is not asked about again.
    asked.clear()
    answers("y")
    guides.main(["--reviewer", "test-reviewer"])
    assert len(asked) == total - 1
    assert f"{total} guides approved" in capsys.readouterr().out


def test_a_changed_guide_needs_a_new_review(output, answers, tmp_path, monkeypatch):
    folder = tmp_path / "docs"
    folder.mkdir()
    guide = folder / "one.md"
    text = "---\ntitle: One\ndomain: ci\n---\nFirst text.\n"
    guide.write_text(text)
    monkeypatch.setattr(guides, "read_guides", lambda: [guides._read_guide(guide)])
    asked = answers("y")
    guides.review("test-reviewer")
    guides.review("test-reviewer")
    assert len(asked) == 1
    guide.write_text(text.replace("First", "Second"))
    guides.review("test-reviewer")
    assert len(asked) == 2


def test_nothing_is_built_without_an_approval(output, answers):
    answers("n")
    with pytest.raises(ValueError, match="No approved documents"):
        guides.review("test-reviewer")
    assert not (output / guides.INDEX).exists()
