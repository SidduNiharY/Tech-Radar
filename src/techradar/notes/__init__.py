"""Handwritten notes intake and safe symbolic math verification (Phase 9 Task 1)."""

from __future__ import annotations

from techradar.notes.handwritten import (
    MAX_IMAGE_BYTES,
    MAX_MATH_LEN,
    SAFE_MATH_LOCALS,
    HandwrittenNote,
    MathCheckResult,
    MathValidationError,
    StepCheckResult,
    check_formula,
    check_solution_steps,
    format_handwritten_markdown,
    queue_handwritten_note_job,
    read_handwriting,
    safe_parse_math,
    validate_math_expression,
    verify_math_equivalence,
    write_handwritten_note,
)

__all__ = [
    "MAX_IMAGE_BYTES",
    "MAX_MATH_LEN",
    "SAFE_MATH_LOCALS",
    "HandwrittenNote",
    "MathCheckResult",
    "MathValidationError",
    "StepCheckResult",
    "check_formula",
    "check_solution_steps",
    "format_handwritten_markdown",
    "queue_handwritten_note_job",
    "read_handwriting",
    "safe_parse_math",
    "validate_math_expression",
    "verify_math_equivalence",
    "write_handwritten_note",
]
