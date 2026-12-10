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
