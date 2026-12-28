"""Allow-list finding metadata; never retain secret matches or scanner diagnostics."""

_FIELDS = {
    "Vulnerabilities": (
        "VulnerabilityID",
        "PkgName",
        "InstalledVersion",
        "FixedVersion",
        "Severity",
        "Status",
    ),
    "Misconfigurations": ("ID", "AVDID", "Severity", "Status"),
    "Secrets": ("RuleID", "Category", "Severity"),
}


def _strings(value, keys):
    return {key: value[key] for key in keys if isinstance(value.get(key), str)}


def public_scan_report(value: dict) -> dict:
    report = _strings(value, ("ArtifactName", "ArtifactID", "ArtifactType"))
    results = []
    for group in value.get("Results") or []:
        if not isinstance(group, dict):
            continue
        public_group = _strings(group, ("Type", "Class"))
        for category, fields in _FIELDS.items():
            if category == "Vulnerabilities" or category in group:
                public_group[category] = [
                    _strings(item, fields)
                    for item in group.get(category) or []
                    if isinstance(item, dict)
                ]
        results.append(public_group)
    report["Results"] = results
    return report
