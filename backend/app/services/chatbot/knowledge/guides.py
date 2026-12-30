"""Review the guides in docs/chatbot-knowledge and build OpsMind's index from them.

Run from backend/ with
``python -m app.services.chatbot.knowledge.guides --reviewer "<your name>"``.
A person reads every guide and answers for it. Only guides that got a yes enter the
index, and a guide that was changed later has to be read again.
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import yaml

from app.services.chatbot.knowledge.contracts import KnowledgeDocument, sha256
from app.services.chatbot.knowledge.pipeline import (
    OUTPUT_ROOT_ENV,
    atomic_output,
    build_index,
    load_approvals,
    validated_output_path,
)

GUIDES = Path(__file__).resolve().parents[5] / "docs/chatbot-knowledge"
LICENSE = "LicenseRef-Operator-Owned"
APPROVALS = "guides.approvals.jsonl"
CANDIDATES = "guides.review.jsonl"
INDEX = "knowledge.sqlite"


def read_guides(folder: Path = GUIDES) -> list[KnowledgeDocument]:
    return [_read_guide(path) for path in sorted(folder.glob("*.md"))]


def _read_guide(path: Path) -> KnowledgeDocument:
    _, header, content = path.read_text(encoding="utf-8").split("---\n", 2)
    content = content.strip()
    return KnowledgeDocument(
        document_id=path.stem,
        kind="runbook",
        split="knowledge",
        validation="documented",
        source_uri=f"repo://opsforge/docs/chatbot-knowledge/{path.name}",
        source_revision=f"sha256:{sha256(content)}",
        license_spdx=LICENSE,
        lineage_group=f"guide-{path.stem}",
        content=content,
        content_sha256=sha256(content),
        **yaml.safe_load(header),
    )


def _earlier_approvals() -> dict[str, dict]:
    path = validated_output_path(APPROVALS)
    if not path.is_file():
        return {}
    reviews = load_approvals(path)
    return {key: review.model_dump(mode="json") for key, review in reviews.items()}


def _approval(guide: KnowledgeDocument, reviewer: str) -> dict:
    return {
        "fingerprint": guide.fingerprint(),
        "reviewed_by": reviewer,
        "reviewed_at": datetime.now(UTC).isoformat(),
        "license_spdx": LICENSE,
        "license_notice": "Written for OpsForge and owned by its operator.",
        "rights_basis": "operator_owned",
        "visibility": "shared_approved",
        "approved_for_retrieval": True,
        "approved_for_training": False,
    }


def _is_correct(guide: KnowledgeDocument, position: str) -> bool:
    print(f"\n{position}  {guide.title}\n\n{guide.content}\n")
    return input("May OpsMind use this guide? [y/N] ").strip().lower() in {"y", "yes"}


def _write(name: str, rows: list[dict]) -> None:
    with atomic_output(name, replace=True) as temporary:
        lines = [json.dumps(row, ensure_ascii=False) + "\n" for row in rows]
        temporary.write_text("".join(lines), encoding="utf-8")


def review(reviewer: str) -> dict:
    """Ask about every guide that is new or changed, then build the index."""
    guides = read_guides()
    earlier = _earlier_approvals()
    approvals = []
    for number, guide in enumerate(guides, 1):
        known = earlier.get(guide.fingerprint())
        if known:
            approvals.append(known)
        elif _is_correct(guide, f"{number}/{len(guides)}"):
            approvals.append(_approval(guide, reviewer))
    _write(APPROVALS, approvals)
    _write(
        CANDIDATES,
        [
            {"fingerprint": guide.fingerprint(), "document": guide.model_dump()}
            for guide in guides
        ],
    )
    return build_index(
        validated_output_path(CANDIDATES),
        validated_output_path(APPROVALS),
        INDEX,
        replace=True,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--reviewer", required=True, help="who answers for the guides")
    result = review(parser.parse_args(argv).reviewer)
    print(f"\n{result['approved_documents']} guides approved.")
    print(f"The index is {validated_output_path(INDEX)} (folder of {OUTPUT_ROOT_ENV}).")


if __name__ == "__main__":
    main()
