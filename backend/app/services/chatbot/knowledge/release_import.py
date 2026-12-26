"""Offline import of the finalized, audited OpsForge artifact release.

Companion provenance and license notices must match each training artifact.
Imported records remain review candidates, never automatically approved.
"""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services.chatbot.knowledge.contracts import sha256
from app.services.chatbot.knowledge.pipeline import (
    _line,
    prepare_documents,
    read_rows,
    write_report,
    validated_output_path,
)


def _unique_index(path, key):
    entries = {}
    for row in read_rows([path]):
        if not row or not isinstance(row.get(key), str) or not row[key]:
            raise ValueError(f"Invalid {key} in release metadata")
        if row[key] in entries:
            raise ValueError(f"Duplicate {key} in release metadata")
        entries[row[key]] = row
    return entries


def _file_map(files):
    if not isinstance(files, list) or not 0 < len(files) <= 32:
        raise ValueError("Invalid release file list")
    result = {}
    for file in files:
        if not isinstance(file, dict) or not isinstance(file.get("path"), str):
            raise ValueError("Invalid release file path")
        path = file["path"]
        if not path or path in result:
            raise ValueError("Duplicate or empty release path")
        result[path] = file
    return result


def _verified_notice(notice, metadata):
    return (
        isinstance(notice, dict)
        and notice.get("repo_url") == metadata.get("source_repo")
        and notice.get("commit_sha") == metadata.get("commit_sha")
        and isinstance(notice.get("content"), str)
        and bool(notice["content"].strip())
        and sha256(notice["content"]) == notice.get("sha256")
    )


def _pinned_url(url, metadata):
    revision = metadata.get("commit_sha")
    repo = metadata.get("source_repo")
    if not all(isinstance(value, str) and value for value in (url, revision, repo)):
        return False
    prefix = repo.rstrip("/")
    return any(
        url.startswith(f"{prefix}{separator}{revision}/")
        for separator in ("/blob/", "/-/blob/")
    )


def _verified_files(artifact, metadata):
    actual = _file_map(artifact.get("files"))
    expected = _file_map(metadata.get("files"))
    if actual.keys() != expected.keys():
        raise ValueError("Artifact/provenance path mismatch")
    files = []
    for path, file in actual.items():
        source = expected[path]
        content = file.get("content")
        url = source.get("source_url")
        if (
            not isinstance(content, str)
            or sha256(content) != source.get("sha256")
            or not _pinned_url(url, metadata)
        ):
            raise ValueError("Artifact/provenance integrity mismatch")
        files.append(
            {
                "path": path,
                "content": content,
                "sha256": source["sha256"],
                "source_url": url,
            }
        )
    return files


def _legacy_metadata(metadata, files):
    return {
        "example_id": metadata["example_id"],
        "repo_url": metadata["source_repo"],
        "commit_sha": metadata["commit_sha"],
        "license_spdx": metadata["license_spdx"],
        "lineage_group": metadata["lineage_group"],
        "split": metadata["split"],
        "artifact_type": metadata["artifact_type"],
        "verification": metadata["verification"],
        "output": {"files": files},
    }


def _join_artifact(artifact, metadata, notices):
    if not metadata or metadata.get("split") != "train":
        raise ValueError("Artifact lacks training-split provenance")
    if artifact.get("artifact_type") != metadata.get("artifact_type"):
        raise ValueError("Artifact type differs from provenance")
    notice_ids = metadata.get("license_notice_ids")
    if not isinstance(notice_ids, list) or not notice_ids:
        raise ValueError("Artifact lacks license notices")
    if not all(
        isinstance(key, str) and _verified_notice(notices.get(key), metadata)
        for key in notice_ids
    ):
        raise ValueError("License notice provenance or integrity mismatch")
    return _legacy_metadata(metadata, _verified_files(artifact, metadata))


def _write_joined_release(release, destination, counts):
    provenance = _unique_index(release / "provenance.jsonl", "example_id")
    notices = _unique_index(release / "license-notices.jsonl", "notice_id")
    counts["provenance_records"] = len(provenance)
    counts["license_notice_records"] = len(notices)
    seen = set()
    with destination.open("w", encoding="utf-8") as handle:
        # Feed split boundaries and file hashes from every held-out record to
        # the existing leakage guard, even though the corpus contains train only.
        for metadata in provenance.values():
            if metadata.get("split") in {"validation", "test"}:
                _line(handle, _legacy_metadata(metadata, metadata["files"]))
                counts["heldout_records"] += 1
        for artifact in read_rows([release / "artifact-corpus-train.jsonl"]):
            counts["artifact_rows"] += 1
            key = artifact.get("id") if artifact else None
            if isinstance(key, str) and key in seen:
                raise ValueError("Duplicate artifact ID; resolve before continuing")
            try:
                if not isinstance(key, str) or not key:
                    raise ValueError("Missing artifact ID")
                seen.add(key)
                normalized = _join_artifact(artifact, provenance.get(key), notices)
            except (ValueError, TypeError, KeyError):
                counts["rejected_artifact_rows"] += 1
                continue
            _line(handle, normalized)
            counts["joined_artifact_rows"] += 1


def prepare_release(release, output, *, heldout_cases=()):
    """Validate a finalized local release without modifying the source or auto-approving."""
    release, output = Path(release), validated_output_path(output)
    counts = Counter()
    with TemporaryDirectory(prefix="opsmind-review-", dir=output.parent) as temporary:
        joined = Path(temporary) / "joined.jsonl"
        _write_joined_release(release, joined, counts)
        prepared = prepare_documents([joined], output, heldout_cases=heldout_cases)
    return {
        **counts,
        **prepared,
        "scope": "local_static_configuration_review_candidates_only",
        "automatically_approved": 0,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-dir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--heldout-cases", action="append", default=[])
    args = parser.parse_args(argv)
    validated_output_path(args.report)
    result = prepare_release(
        args.release_dir, args.output, heldout_cases=args.heldout_cases
    )
    write_report(args.report, result)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
