"""YARA-X rule compilation, scanning, and fail-closed tests (Intake Gateway step 6)."""

from __future__ import annotations

from pathlib import Path

import yara_x

from techradar.intake.rules import check_rules, load_rules

REPO_YARA_DIR = Path(__file__).resolve().parents[2] / "infra" / "intake" / "yara"


def test_repo_yara_rules_compile_cleanly_with_yara_x():
    rules = load_rules(REPO_YARA_DIR)
    assert isinstance(rules, yara_x.Rules)


def test_yara_x_matches_pdf_js_openaction_and_embedded_pe():
    rules = load_rules(REPO_YARA_DIR)
    assert isinstance(rules, yara_x.Rules)

    pdf_step = check_rules(rules, b"%PDF-1.4\n<< /JavaScript 1 0 R /OpenAction 2 0 R >>\n")
    assert pdf_step.outcome == "quarantine"
    assert "pdf_js_openaction" in pdf_step.detail

    pe_step = check_rules(rules, b"MZ\x90\x00\x03\x00This program cannot be run in DOS mode.")
    assert pe_step.outcome == "quarantine"
    assert "embedded_pe" in pe_step.detail

    clean_step = check_rules(rules, b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n")
    assert clean_step.outcome == "ok"


def test_yara_x_compiles_custom_multi_file_namespaces_without_collision(tmp_path: Path):
    (tmp_path / "a.yar").write_text(
        'rule custom_marker { strings: $s = "EVIL_PAYLOAD_A" condition: $s }\n',
        encoding="utf-8",
    )
    (tmp_path / "b.yar").write_text(
        'rule custom_marker { strings: $s = "EVIL_PAYLOAD_B" condition: $s }\n',
        encoding="utf-8",
    )
    rules = load_rules(tmp_path)
    assert isinstance(rules, yara_x.Rules)

    step = check_rules(rules, b"prefix EVIL_PAYLOAD_B suffix")
    assert step.outcome == "quarantine"
    assert "custom_marker" in step.detail


def test_yara_x_disallows_include_directives(tmp_path: Path):
    (tmp_path / "inc.yar").write_text(
        'include "/etc/passwd"\nrule r { condition: true }\n',
        encoding="utf-8",
    )
    assert load_rules(tmp_path) is None


def test_yara_x_missing_or_empty_dir_returns_none(tmp_path: Path):
    assert load_rules(tmp_path / "nonexistent") is None
    assert load_rules(tmp_path) is None


def test_check_rules_fails_closed_on_scanner_error(monkeypatch):
    rules = load_rules(REPO_YARA_DIR)
    assert isinstance(rules, yara_x.Rules)

    class FailingScanner:
        def __init__(self, _rules):
            pass

        def set_timeout(self, _seconds: int) -> None:
            pass

        def scan(self, _data: bytes):
            raise TimeoutError("yara-x scan timed out")

    monkeypatch.setattr(yara_x, "Scanner", FailingScanner)
    step = check_rules(rules, b"benign text")
    assert step.outcome == "quarantine"
    assert "YARA-X scan failed" in step.detail
