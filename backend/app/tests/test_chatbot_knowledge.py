"""Offline ingestion, exact approval, retrieval and isolated SFT export regressions."""

import json

import pytest

from app.services.chatbot.knowledge.contracts import (
    KnowledgeDocument,
    TrainingCase,
    sha256,
)
from app.services.chatbot.knowledge.index import search
from app.services.chatbot.knowledge.pipeline import (
    build_index,
    evaluate,
    prepare_documents,
)


@pytest.fixture(autouse=True)
def configure_operator_output_root(tmp_path, monkeypatch):
    monkeypatch.setenv("OPSMIND_KNOWLEDGE_OUTPUT_ROOT", str(tmp_path.resolve()))


def write_rows(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def document(id="crash", **overrides):
    content = overrides.pop(
        "content",
        "CrashLoopBackOff: inspect container termination reason, prior logs and readiness probes.",
    )
    return KnowledgeDocument.model_validate(
        {
            "document_id": id,
            "title": "Container troubleshooting",
            "kind": "runbook",
            "domain": "kubernetes",
            "split": "knowledge",
            "validation": "documented",
            "source_uri": f"repo://opsforge/docs/{id}.md",
            "source_revision": "v1",
            "license_spdx": "LicenseRef-Operator-Owned",
            "lineage_group": id,
            "content": content,
            "content_sha256": sha256(content),
            **overrides,
        }
    )


def approval(record, *, training=False, retrieval=True):
    return {
        "fingerprint": record.fingerprint(),
        "reviewed_by": "test-reviewer",
        "reviewed_at": "2026-01-01T00:00:00Z",
        "license_spdx": record.license_spdx,
        "license_notice": "Synthetic test fixture only.",
        "rights_basis": "operator_owned"
        if record.license_spdx == "LicenseRef-Operator-Owned"
        else "permissive_license",
        "visibility": "shared_approved",
        "approved_for_retrieval": retrieval,
        "approved_for_training": training,
    }


def candidate(doc):
    return {"fingerprint": doc.fingerprint(), "document": doc.model_dump(mode="json")}


@pytest.fixture
def approved_index(tmp_path):
    doc = document()
    source = write_rows(tmp_path / "raw.jsonl", [doc.model_dump(mode="json")])
    candidates = tmp_path / "candidates.jsonl"
    assert prepare_documents([source], candidates)["review_candidates"] == 1
    reviews = write_rows(tmp_path / "reviews.jsonl", [approval(doc)])
    index = tmp_path / "index.sqlite"
    report = build_index(candidates, reviews, index)
    assert report["approved_documents"] == 1
    assert report["chunks"] == 1
    return index, doc, report["index_version"]


def test_approved_index_and_evaluation(approved_index, tmp_path):
    index, doc, version = approved_index
    rows, actual = search(index, 'CrashLoopBackOff " OR *', 3)
    assert actual == version
    assert rows[0]["document_id"] == doc.document_id
    assert rows[0]["content"] == doc.content
    queries = write_rows(
        tmp_path / "queries.jsonl",
        [{"query": "CrashLoopBackOff", "expected_document_ids": [doc.document_id]}],
    )
    result = evaluate(index, queries)
    assert result["hit_rate"] == result["mean_reciprocal_rank"] == 1


def test_prepare_filters_heldout_duplicates_and_unsafe(tmp_path):
    allowed = document()
    heldout = document("heldout", split="test", content="GitOps drift")
    related = document("related", lineage_group="heldout", content="GitOps sync errors")
    same_content = document("other", content=heldout.content)
    invalid = allowed.model_dump(mode="json")
    invalid.update(document_id="bad", content="changed")
    bad_secret = allowed.model_dump(mode="json")
    bad_secret.update(
        document_id="secret", content="kind: Secret\nstringData:\n  x: value"
    )
    bad_secret["content_sha256"] = sha256(bad_secret["content"])
    source = write_rows(
        tmp_path / "raw.jsonl",
        [
            allowed.model_dump(mode="json"),
            allowed.model_dump(mode="json"),
            heldout.model_dump(mode="json"),
            related.model_dump(mode="json"),
            same_content.model_dump(mode="json"),
            invalid,
            bad_secret,
        ],
    )
    candidates = tmp_path / "candidates.jsonl"
    result = prepare_documents([source], candidates)
    assert result["review_candidates"] == 1
    assert result["duplicates"] == 1
    assert result["excluded_heldout_lineage_or_content"] == 2
    assert result["invalid_records"] == 2
    with pytest.raises(ValueError):
        document(
            "risky",
            kind="configuration_example",
            validation="static_only",
            content="privileged: true",
        )


def test_legacy_candidates_remain_static_and_require_review(tmp_path):
    content = "FROM python:3.13-slim\nEXPOSE 8000\n"
    raw = {
        "example_id": "demo",
        "repo_url": "https://example.com/demo",
        "commit_sha": "a" * 40,
        "license_spdx": "MIT",
        "lineage_group": "demo",
        "split": "train",
        "artifact_type": "dockerfile",
        "output": {
            "files": [
                {
                    "path": "Dockerfile",
                    "content": content,
                    "sha256": sha256(content),
                    "source_url": "https://example.com/demo/blob/"
                    + "a" * 40
                    + "/Dockerfile",
                }
            ]
        },
        "verification": {
            "source_retrieved_at_pinned_commit": True,
            "archive_content_verified": True,
            "license_notice_content_verified": True,
            "syntax_checked": True,
            "credential_screen_v3": "passed conservative screening",
        },
    }
    source = write_rows(tmp_path / "legacy.jsonl", [raw, {**raw, "verification": {}}])
    candidates = tmp_path / "candidates.jsonl"
    result = prepare_documents([source], candidates)
    assert result["review_candidates"] == 1
    assert result["invalid_records"] == 1
    row = json.loads(candidates.read_text())
    assert row["document"]["validation"] == "static_only"
    reviews = write_rows(tmp_path / "reviews.jsonl", [])
    index = tmp_path / "approval-required.sqlite"
    with pytest.raises(ValueError, match="No approved"):
        build_index(candidates, reviews, index)
    assert not index.exists()


def test_build_rejects_tampered_approval_and_heldout(tmp_path):
    allowed = document()
    heldout = document(
        "hold", split="test", lineage_group=allowed.lineage_group, content="Other data"
    )
    source = write_rows(
        tmp_path / "candidates.jsonl", [candidate(allowed), candidate(heldout)]
    )
    reviews = write_rows(
        tmp_path / "reviews.jsonl", [approval(allowed), approval(heldout)]
    )
    index = tmp_path / "index.sqlite"
    with pytest.raises(ValueError, match="No approved"):
        build_index(source, reviews, index)
    assert not index.exists()
    write_rows(source, [{**candidate(allowed), "fingerprint": "a" * 64}])
    with pytest.raises(ValueError, match="No approved"):
        build_index(source, reviews, index)
    assert not index.exists()


def training_case(split, **overrides):
    base = {
        "case_id": split,
        "split": split,
        "task": "kubernetes",
        "question": f"Explain scenario {split}",
        "source_uri": f"repo://opsforge/docs/{split}.md",
        "source_revision": "v1",
        "license_spdx": "LicenseRef-Operator-Owned",
        "lineage_group": split,
        "evidence": [
            {
                "id": "example",
                "source_type": "knowledge",
                "status": "ok",
                "origin": "synthetic",
                "content": f"Scenario {split}",
            }
        ],
        "answer": {
            "answer": "Inspect the supplied observation.",
            "evidence_ids": ["example"],
        },
        "verification": "synthetic",
    }
    return TrainingCase.model_validate({**base, **overrides})


def test_sft_holdout_excludes_related_knowledge_at_prepare_and_build(tmp_path):
    heldout = training_case("test")
    source_cases = write_rows(
        tmp_path / "heldout.jsonl", [heldout.model_dump(mode="json")]
    )
    blocked = document(
        "heldout-related",
        lineage_group=heldout.lineage_group,
        content="Related runbook",
    )
    allowed = document()
    source = write_rows(
        tmp_path / "raw.jsonl",
        [blocked.model_dump(mode="json"), allowed.model_dump(mode="json")],
    )
    prepared = tmp_path / "prepared.jsonl"
    counts = prepare_documents([source], prepared, heldout_cases=[source_cases])
    assert counts["excluded_heldout_lineage_or_content"] == 1
    assert counts["review_candidates"] == 1
    # A manually constructed candidate cannot bypass the same holdout exclusion.
    write_rows(prepared, [candidate(blocked), candidate(allowed)])
    reviews = write_rows(
        tmp_path / "reviews.jsonl", [approval(blocked), approval(allowed)]
    )
    index = tmp_path / "index.sqlite"
    report = build_index(prepared, reviews, index, heldout_cases=[source_cases])
    assert report["approved_documents"] == report["excluded_heldout"] == 1
    assert search(index, "Related runbook")[0] == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"source_uri": "http://example.com/runbook"},
        {"source_uri": "https://example.com/runbook?token=abc"},
        {"source_uri": "repo://other/docs/runbook"},
        {"source_revision": "latest"},
        {"license_spdx": "NOASSERTION"},
        {"kind": "configuration_example"},
        {"kind": "troubleshooting_case", "validation": "verified_fix"},
        {"artifact_path": ".env.production"},
        {"content": "authorization: Bearer sample-opaque-value"},
    ],
)
def test_document_provenance_and_safety_validation(overrides):
    with pytest.raises(ValueError):
        document("blocked", **overrides)


def test_review_and_training_case_contracts():
    from app.services.chatbot.knowledge.contracts import Approval, approved

    doc = document()
    review = approval(doc)
    for changes in (
        {"reviewed_at": "2026-01-01T00:00:00"},
        {"license_spdx": "unknown"},
        {"approved_for_retrieval": False},
        {"rights_basis": "permissive_license"},
        {"license_spdx": "MIT"},
        {"license_notice": "authorization: Bearer sample-opaque-value"},
    ):
        with pytest.raises(ValueError):
            Approval.model_validate({**review, **changes})
    permission = Approval.model_validate(approval(doc, training=True, retrieval=False))
    assert approved(doc, permission, training=True)
    assert not approved(doc, permission)
    assert not approved(document("other"), permission, training=True)
    case = training_case("train")
    assert len(case.fingerprint()) == 64
    for changes in (
        {"evidence": case.evidence * 2},
        {"answer": {"answer": "Observe.", "evidence_ids": ["missing"]}},
        {"verification": "verified_fix"},
        {
            "verification": "verified_fix",
            "validation_reference": "repo://opsforge/docs/proof.md",
        },
        {"question": "authorization: Bearer sample-opaque-value"},
    ):
        with pytest.raises(ValueError):
            training_case("train", **changes)


def test_reader_bounds_and_atomic_outputs(tmp_path, monkeypatch):
    import gzip
    from app.services.chatbot.knowledge import pipeline

    source = tmp_path / "input.jsonl.gz"
    with gzip.open(source, "wb") as handle:
        handle.write(b'{"id":1}\n[2]\ninvalid\n' + b"x" * 70 + b'\n{"id":2}\n')
    monkeypatch.setattr(pipeline, "MAX_RECORD_BYTES", 32)
    assert list(pipeline.read_rows([source])) == [
        {"id": 1},
        None,
        None,
        None,
        {"id": 2},
    ]
    monkeypatch.setattr(pipeline, "MAX_ROWS", 2)
    with pytest.raises(ValueError, match="record limit"):
        list(pipeline.read_rows([source]))
    output = tmp_path / "report.json"
    pipeline.write_report(output, {"count": 1})
    with pytest.raises(FileExistsError):
        pipeline.write_report(output, {"count": 2})
    assert json.loads(output.read_text()) == {"count": 1}
    pipeline.write_report(output, {"count": 2}, replace=True)
    assert json.loads(output.read_text()) == {"count": 2}


def test_duplicate_and_conflicting_dataset_ids(tmp_path, monkeypatch):
    from app.services.chatbot.knowledge import pipeline

    doc = document()
    conflict = document("crash", content="Different content")
    source = write_rows(
        tmp_path / "raw.jsonl",
        [doc.model_dump(mode="json"), conflict.model_dump(mode="json")],
    )
    output = tmp_path / "candidates"
    with pytest.raises(ValueError, match="Conflicting document IDs"):
        prepare_documents([source], output)
    assert not output.exists()
    source = write_rows(
        source,
        [
            doc.model_dump(mode="json"),
            document("other", content="Other content").model_dump(mode="json"),
        ],
    )
    monkeypatch.setattr(pipeline, "MAX_DOCUMENTS", 1)
    with pytest.raises(ValueError, match="Document limit"):
        prepare_documents([source], output)
    assert not output.exists()
    reviews = write_rows(tmp_path / "approvals", [approval(doc), approval(doc)])
    with pytest.raises(ValueError, match="Duplicate review"):
        pipeline.load_approvals(reviews)


def test_retrieval_is_bounded_and_integrity_checked(tmp_path):
    import sqlite3
    from contextlib import closing
    from app.services.chatbot.knowledge.index import (
        chunks,
        knowledge_evidence,
        query_expression,
    )

    content = (
        "CrashLoopBackOff: check prior logs and verify the container termination reason.\n"
        * 100
    )
    doc = document(
        "multiple",
        content=content,
        kind="troubleshooting_case",
        validation="verified_fix",
        validation_reference="repo://opsforge/docs/test.md",
    )
    assert len(list(chunks(content))) > 3
    raw = write_rows(tmp_path / "raw", [candidate(doc)])
    reviews = write_rows(tmp_path / "reviews", [approval(doc)])
    index = tmp_path / "index.sqlite"
    report = build_index(raw, reviews, index)
    rows, version = search(index, "CrashLoopBackOff", 6)
    assert len(rows) == 2
    assert version == report["index_version"]
    refs, context = knowledge_evidence(rows, version)
    assert len(refs) == len(context) == 2
    assert "content" not in refs[0]
    assert context[0]["content"] == rows[0]["content"]
    assert refs[0]["validation_reference"] == doc.validation_reference
    assert search(index, "what is the", 3)[0] == []
    assert (
        query_expression(
            "one one two " + " ".join(f"word{i}" for i in range(20))
        ).count(" OR ")
        == 11
    )
    with closing(sqlite3.connect(index)) as db, db:
        db.execute("UPDATE chunks SET content = 'tampered'")
    with pytest.raises(ValueError, match="integrity"):
        search(index, "CrashLoopBackOff")
    with closing(sqlite3.connect(index)) as db, db:
        db.execute("UPDATE manifest SET value = '0' WHERE key = 'schema_version'")
    with pytest.raises(ValueError, match="Unsupported knowledge index"):
        search(index, "anything")


def test_pipeline_cli_and_evaluation_errors(tmp_path, capsys):
    from app.services.chatbot.knowledge import pipeline

    doc = document()
    source = write_rows(tmp_path / "raw.jsonl", [doc.model_dump(mode="json")])
    candidates = tmp_path / "knowledge.review.jsonl"
    index = tmp_path / "knowledge.sqlite"
    reviews = write_rows(tmp_path / "reviews.jsonl", [approval(doc)])
    questions = write_rows(
        tmp_path / "queries.jsonl",
        [{"query": "CrashLoopBackOff", "expected_document_ids": ["crash"]}],
    )
    for name, args, report_name in (
        ("prepare", ["--input", str(source)], "prepare.report.json"),
        (
            "build",
            [
                "--candidates",
                str(candidates),
                "--approvals",
                str(reviews),
            ],
            "build.report.json",
        ),
        (
            "evaluate",
            ["--index", str(index), "--queries", str(questions)],
            "retrieval-eval.report.json",
        ),
    ):
        report = tmp_path / report_name
        pipeline.main([name, *args])
        assert json.loads(report.read_text()) == json.loads(capsys.readouterr().out)
    for invalid in ([], [{"query": "CrashLoopBackOff"}], [{"query": 123}]):
        write_rows(questions, invalid)
        with pytest.raises(ValueError):
            evaluate(index, questions)


def _release_fixture(root, *, content=None):
    content = content or "FROM python:3.13-slim\nEXPOSE 8000\n"
    repo = "https://github.com/example/project"
    commit = "a" * 40
    path = "Dockerfile"
    file = {
        "path": path,
        "sha256": sha256(content),
        "source_url": f"{repo}/blob/{commit}/{path}",
    }
    meta = {
        "example_id": "artifact",
        "artifact_type": "dockerfile",
        "source_repo": repo,
        "commit_sha": commit,
        "split": "train",
        "lineage_group": "project",
        "license_spdx": "MIT",
        "license_notice_ids": ["notice"],
        "files": [file],
        "verification": {
            "source_retrieved_at_pinned_commit": True,
            "archive_content_verified": True,
            "license_notice_content_verified": True,
            "syntax_checked": True,
            "credential_screen_v3": "passed conservative screening",
        },
    }
    notice = {
        "notice_id": "notice",
        "repo_url": repo,
        "commit_sha": commit,
        "content": "Example fixture notice",
        "sha256": sha256("Example fixture notice"),
    }
    artifact = {
        "id": "artifact",
        "artifact_type": "dockerfile",
        "files": [{"path": path, "content": content}],
    }
    write_rows(root / "provenance.jsonl", [meta])
    write_rows(root / "license-notices.jsonl", [notice])
    write_rows(root / "artifact-corpus-train.jsonl", [artifact])
    return meta, notice, artifact


def test_finalized_release_import_and_heldout_exclusion(tmp_path, capsys):
    from app.services.chatbot.knowledge.release_import import main, prepare_release

    release = tmp_path / "release"
    release.mkdir()
    meta, notice, artifact = _release_fixture(release)
    candidates = tmp_path / "configuration.review.jsonl"
    report = tmp_path / "configuration.report.json"
    main(["--release-dir", str(release)])
    result = json.loads(report.read_text())
    assert json.loads(capsys.readouterr().out) == result
    assert result["review_candidates"] == result["joined_artifact_rows"] == 1
    assert result["automatically_approved"] == 0
    document = json.loads(candidates.read_text())["document"]
    assert document["validation"] == "static_only"
    assert document["content_sha256"] == meta["files"][0]["sha256"]
    # Held-out provenance is consulted even though the artifact corpus is train-only.
    heldout = {**meta, "example_id": "heldout", "split": "validation"}
    write_rows(release / "provenance.jsonl", [meta, heldout])
    result = prepare_release(release, tmp_path / "excluded.jsonl")
    assert result["heldout_records"] == 1
    assert result["excluded_heldout_lineage_or_content"] == 1
    assert result.get("review_candidates", 0) == 0


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "notice_hash",
        "notice_repo",
        "content",
        "source",
        "path",
        "split",
        "type",
        "notice_missing",
    ],
)
def test_release_import_rejects_unverified_inputs(tmp_path, case):
    from app.services.chatbot.knowledge.release_import import prepare_release

    meta, notice, artifact = _release_fixture(tmp_path)
    if case == "missing":
        artifact["id"] = "other"
    elif case == "notice_hash":
        notice["content"] = "Changed notice"
    elif case == "notice_repo":
        notice["repo_url"] = "https://github.com/other/repo"
    elif case == "content":
        artifact["files"][0]["content"] += "\nRUN echo changed"
    elif case == "source":
        meta["files"][0]["source_url"] = (
            "https://github.com/foreign/repo/blob/" + meta["commit_sha"] + "/Dockerfile"
        )
    elif case == "path":
        artifact["files"][0]["path"] = "other"
    elif case == "split":
        meta["split"] = "test"
    elif case == "type":
        artifact["artifact_type"] = "kubernetes"
    else:
        meta["license_notice_ids"] = []
    write_rows(tmp_path / "provenance.jsonl", [meta])
    write_rows(tmp_path / "license-notices.jsonl", [notice])
    write_rows(tmp_path / "artifact-corpus-train.jsonl", [artifact])
    output = tmp_path / "review.jsonl"
    result = prepare_release(tmp_path, output)
    assert result["rejected_artifact_rows"] == 1
    assert output.read_text() == ""


def test_release_duplicate_provenance_and_artifact_ids_fail_closed(tmp_path):
    from app.services.chatbot.knowledge.release_import import prepare_release

    meta, notice, artifact = _release_fixture(tmp_path)
    output = tmp_path / "review.jsonl"
    write_rows(tmp_path / "provenance.jsonl", [meta, meta])
    with pytest.raises(ValueError, match="Duplicate example_id"):
        prepare_release(tmp_path, output)
    write_rows(tmp_path / "provenance.jsonl", [meta])
    write_rows(tmp_path / "artifact-corpus-train.jsonl", [artifact, artifact])
    with pytest.raises(ValueError, match="Duplicate artifact ID"):
        prepare_release(tmp_path, output)
    assert not output.exists()


def test_output_root_blocks_absolute_traversal_nested_names_and_symlinks(
    tmp_path, monkeypatch
):
    from app.services.chatbot.knowledge.pipeline import write_report

    root = tmp_path / "output"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("OPSMIND_KNOWLEDGE_OUTPUT_ROOT", str(root.resolve()))
    outside = tmp_path / "protected.json"
    outside.write_text("must not change")
    for path in (
        outside,
        root / ".." / "protected.json",
        "../protected.json",
        "nested/report.json",
        "disallowed name.json",
    ):
        with pytest.raises(ValueError):
            write_report(path, {"unexpected": True}, replace=True)
    link = root / "link.json"
    link.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        write_report(link, {"unexpected": True}, replace=True)
    dangling = root / "dangling.json"
    dangling.symlink_to(tmp_path / "missing.json")
    with pytest.raises(ValueError, match="symlink"):
        write_report(dangling, {"unexpected": True})
    assert outside.read_text() == "must not change"
    assert not (tmp_path / "missing.json").exists()
    write_report("report.json", {"count": 2})
    assert json.loads((root / "report.json").read_text()) == {"count": 2}
    assert sorted(p.name for p in root.iterdir()) == [
        "dangling.json",
        "link.json",
        "report.json",
    ]


def test_output_root_must_be_explicit_existing_and_private(tmp_path, monkeypatch):
    from app.services.chatbot.knowledge.pipeline import write_report

    output = tmp_path / "report.json"
    monkeypatch.delenv("OPSMIND_KNOWLEDGE_OUTPUT_ROOT", raising=False)
    with pytest.raises(ValueError, match="Set OPSMIND"):
        write_report(output, {})
    monkeypatch.setenv("OPSMIND_KNOWLEDGE_OUTPUT_ROOT", "relative")
    with pytest.raises(ValueError, match="must be absolute"):
        write_report(output, {})
    file = tmp_path / "not-directory"
    file.write_text("protected")
    monkeypatch.setenv("OPSMIND_KNOWLEDGE_OUTPUT_ROOT", str(file))
    with pytest.raises(ValueError, match="must be a directory"):
        write_report(output, {})
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    monkeypatch.setenv("OPSMIND_KNOWLEDGE_OUTPUT_ROOT", str(shared))
    with pytest.raises(ValueError, match="not group/world writable"):
        write_report("report.json", {})
    assert not output.exists()


def test_pem_redaction_handles_multiple_and_unterminated_keys():
    from app.services.chatbot.redaction import redact

    # Fabricated marker payloads, not keys or credentials.
    first = "-----BEGIN PRIVATE KEY-----\nexample-one\n-----END PRIVATE KEY-----"
    second = "-----BEGIN RSA PRIVATE KEY-----\nexample-two"
    assert (
        redact(f"before {first} between {second}")
        == "before [REDACTED] between [REDACTED]"
    )


def test_cli_rejects_caller_selected_destinations(tmp_path, monkeypatch):
    from app.services.chatbot.knowledge import pipeline, release_import

    root = tmp_path / "output"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("OPSMIND_KNOWLEDGE_OUTPUT_ROOT", str(root.resolve()))
    protected = tmp_path / "protected.json"
    protected.write_text("protected")
    for command, args in (
        (pipeline.main, ["prepare", "--input", "unused", "--output"]),
        (pipeline.main, ["prepare", "--input", "unused", "--report"]),
        (
            pipeline.main,
            ["build", "--candidates", "unused", "--approvals", "unused", "--index"],
        ),
        (
            pipeline.main,
            ["evaluate", "--index", "unused", "--queries", "unused", "--report"],
        ),
        (release_import.main, ["--release-dir", "unused", "--output"]),
        (release_import.main, ["--release-dir", "unused", "--report"]),
    ):
        with pytest.raises(SystemExit) as err:
            command([*args, str(protected)])
        assert err.value.code == 2
    assert protected.read_text() == "protected"
    assert list(root.iterdir()) == []


def test_runtime_retrieval_uses_reviewed_index_and_keeps_raw_text_out_of_evidence(
    approved_index, monkeypatch
):
    from app.core.config import settings
    from app.services.chatbot import inference, orchestrator

    index, doc, version = approved_index
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_PATH", str(index))
    context_seen = []

    def unavailable_model(_question, context, _history):
        context_seen.extend(context)
        return None

    monkeypatch.setattr(inference, "get_answer", unavailable_model)
    response = orchestrator.answer_question("Why CrashLoopBackOff?", None, None, [])
    assert response["status"] == "degraded"
    assert response["validation_status"] == "not_run"
    assert response["repair_suggestions"] == []
    evidence = response["evidence"][0]
    assert evidence["source_type"] == "knowledge"
    assert evidence["source_uri"] == doc.source_uri
    assert evidence["index_version"] == version
    assert "content" not in evidence
    assert context_seen[0]["content"] == doc.content
    assert evidence["id"] in response["evidence_ids"]
    unrelated = orchestrator.answer_question("unrelated greeting", None, None, [])
    assert not unrelated["evidence"]


def test_runtime_retrieval_reports_unavailable_index_without_exposing_path(
    tmp_path, monkeypatch
):
    from app.core.config import settings
    from app.services.chatbot import inference, orchestrator

    monkeypatch.setattr(inference, "get_answer", lambda *_: None)
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", False)
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_PATH", "")
    disabled = orchestrator.answer_question("CrashLoopBackOff", None, None, [])
    assert len(disabled["missing_evidence"]) == 1
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", True)
    unconfigured = orchestrator.answer_question("CrashLoopBackOff", None, None, [])
    assert unconfigured["missing_evidence"][-1] == "The approved reference guides"
    path = tmp_path / "secret-local-path"
    path.write_text("not a SQLite database")
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_PATH", str(path))
    invalid = orchestrator.answer_question("CrashLoopBackOff", None, None, [])
    assert invalid["missing_evidence"][-1] == "The approved reference guides"
    assert str(path) not in str(invalid)
