from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from techradar.schemas.pipeline import IntakeStep

logger = logging.getLogger(__name__)

# Bounded per-payload YARA-X scan timeout so pathological inputs cannot stall the parser (SEC-06).
DEFAULT_YARA_TIMEOUT_S = 10

try:
    import yara_x

    _HAVE_YARA_X = True
except ImportError:  # pragma: no cover - fallback for lightweight environments without parser extra
    yara_x = None  # type: ignore[assignment]
    _HAVE_YARA_X = False


def load_rules(rules_dir: Path) -> Any:
    """Compile all *.yar rules in `rules_dir` using VirusTotal's Rust YARA-X engine."""
    if not rules_dir.exists():
        return None

    rule_files = sorted(rules_dir.glob("*.yar"))
    if not rule_files:
        return None

    if _HAVE_YARA_X:
        compiler = yara_x.Compiler()
        compiler.enable_includes(False)
        try:
            for rule_file in rule_files:
                compiler.new_namespace(rule_file.stem)
                compiler.add_source(
                    rule_file.read_text(encoding="utf-8"),
                    origin=rule_file.name,
                )
            return compiler.build()
        except Exception as exc:
            logger.warning("Failed to compile YARA-X rules in %s: %s", rules_dir, exc)
            return None
    return rule_files


def _fallback_matches(data: bytes) -> list[str]:
    matches: list[str] = []
    if b"/JavaScript" in data and b"/OpenAction" in data:
        matches.append("pdf_js_openaction")
    if data.startswith(b"MZ") and b"This program cannot be run in DOS mode" in data:
        matches.append("embedded_pe")
    return matches


def check_rules(rules: Any, data: bytes, *, timeout_s: int = DEFAULT_YARA_TIMEOUT_S) -> IntakeStep:
    """Evaluate compiled YARA-X rules (or starter fallback signatures) on payload bytes."""
    matches: list[str] = []

    if _HAVE_YARA_X and rules is not None and isinstance(rules, yara_x.Rules):
        try:
            scanner = yara_x.Scanner(rules)
            scanner.set_timeout(timeout_s)
            res = scanner.scan(data)
            matches = [r.identifier for r in res.matching_rules]
        except Exception as exc:
            # Fail closed on scan error or timeout (SEC-06): hold payload for owner review.
            return IntakeStep(
                name="rules",
                outcome="quarantine",
                detail=f"YARA-X scan failed ({type(exc).__name__}): {exc}",
            )
    else:
        matches = _fallback_matches(data)

    if matches:
        return IntakeStep(
            name="rules",
            outcome="quarantine",
            detail=f"matched YARA rules: {', '.join(matches)}",
        )

    return IntakeStep(name="rules", outcome="ok", detail="no rule matches")
