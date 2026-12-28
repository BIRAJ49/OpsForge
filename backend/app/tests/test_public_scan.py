from app.schemas.security_scan import SecurityScanOut, SecurityScanSummary
from app.utils.scan_report import public_scan_report


def test_saved_scan_omits_diagnostics_and_preserves_findings():
    report = public_scan_report(
        {
            "stderr": "internal scanner failure",
            "Results": [
                {
                    "Vulnerabilities": [
                        {"VulnerabilityID": "CVE-TEST", "private": "internal"}
                    ]
                }
            ],
        }
    )
    assert report == {
        "Results": [{"Vulnerabilities": [{"VulnerabilityID": "CVE-TEST"}]}]
    }


def test_incomplete_findings_do_not_break_a_report():
    report = public_scan_report(
        {
            "Results": [
                "unexpected",
                {"Secrets": [None, {"RuleID": 7}], "Vulnerabilities": None},
                {"Misconfigurations": [{"Title": "x" * 500, "CauseMetadata": None}]},
            ]
        }
    )
    assert report["Results"] == [
        {"Vulnerabilities": [], "Secrets": [{}]},
        {"Vulnerabilities": [], "Misconfigurations": [{"Title": "x" * 300}]},
    ]
    assert public_scan_report(report) == report


def test_scans_without_a_saved_report_stay_readable():
    assert SecurityScanOut.public_result(None) is None
    assert SecurityScanSummary.public_result(None) is None
