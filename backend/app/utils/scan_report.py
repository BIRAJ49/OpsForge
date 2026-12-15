def public_scan_report(value: dict) -> dict:
    """Keep vulnerability findings usable while omitting arbitrary scanner diagnostics."""
    report = {
        key: value[key]
        for key in ("ArtifactName", "ArtifactID", "ArtifactType")
        if isinstance(value.get(key), str)
    }
    results = []
    for group in value.get("Results") or []:
        if not isinstance(group, dict):
            continue
        public_group = {
            key: group[key]
            for key in ("Type", "Class")
            if isinstance(group.get(key), str)
        }
        public_group["Vulnerabilities"] = [
            {
                key: item[key]
                for key in (
                    "VulnerabilityID",
                    "PkgName",
                    "InstalledVersion",
                    "FixedVersion",
                    "Severity",
                    "Status",
                )
                if isinstance(item.get(key), str)
            }
            for item in group.get("Vulnerabilities") or []
            if isinstance(item, dict)
        ]
        results.append(public_group)
    report["Results"] = results
    return report
