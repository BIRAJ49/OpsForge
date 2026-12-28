"""Allow-list finding metadata; never retain secret matches or scanner diagnostics."""

FINDING_GROUPS = {
    "Vulnerabilities": (
        "VulnerabilityID",
        "PkgName",
        "InstalledVersion",
        "FixedVersion",
        "Title",
        "Severity",
        "Status",
    ),
    "Misconfigurations": (
        "ID",
        "AVDID",
        "Title",
        "Resolution",
        "Severity",
        "Status",
    ),
    "Secrets": ("RuleID", "Category", "Title", "Severity"),
}
MAX_TEXT = 300


def _strings(value, keys):
    return {
        key: value[key][:MAX_TEXT] for key in keys if isinstance(value.get(key), str)
    }


def _finding(item: dict, fields: tuple[str, ...]) -> dict:
    finding = _strings(item, fields)
    # Trivy puts the line of a misconfiguration under its cause.
    cause = item.get("CauseMetadata")
    nested = cause.get("StartLine") if isinstance(cause, dict) else None
    line = item.get("StartLine") or nested
    if isinstance(line, int):
        finding["StartLine"] = line
    return finding


def public_scan_report(value: dict) -> dict:
    report = _strings(value, ("ArtifactName", "ArtifactID", "ArtifactType"))
    if isinstance(value.get("UnknownCount"), int):
        report["UnknownCount"] = value["UnknownCount"]
    results = []
    for group in value.get("Results") or []:
        if not isinstance(group, dict):
            continue
        public_group = _strings(group, ("Target", "Type", "Class"))
        for category, fields in FINDING_GROUPS.items():
            if category == "Vulnerabilities" or category in group:
                public_group[category] = [
                    _finding(item, fields)
                    for item in group.get(category) or []
                    if isinstance(item, dict)
                ]
        results.append(public_group)
    report["Results"] = results
    return report
