"""The approved model list, `infra/models/approved.yaml` (Phase 10 Task 2). SEC-23, D10, D29.

Only a tag on this list, for a role the list names, can be requested, pulled or switched to.
The file is hand-edited by the owner; this module only reads it. A missing, oversized or
malformed file is an error (callers refuse everything), never an empty "allow all".
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from techradar.llm.roles import Role

APPROVED_PATHS = (Path("/infra/models/approved.yaml"), Path("infra/models/approved.yaml"))
APPROVED_PATH = APPROVED_PATHS[-1]
MAX_FILE_BYTES = 64_000
MAX_ENTRIES = 100

# The same shape as `RoleModel.ollama_tag`: lower case, no spaces, no slashes.
Tag = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]*(:[a-z0-9._-]+)?$")]
Family = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")]


class ApprovedListError(ValueError):
    """The approved list is missing or malformed."""


class ApprovedEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tag: Tag = Field(max_length=100)
    family: Family
    roles: tuple[Role, ...] = Field(min_length=1, max_length=len(Role))
    note: str = Field(default="", max_length=200)


def default_approved_path() -> Path:
    """`/infra/models/approved.yaml` in a container, the repo copy otherwise."""
    return next((p for p in APPROVED_PATHS if p.is_file()), APPROVED_PATH)


def load_approved(path: Path | None = None) -> tuple[ApprovedEntry, ...]:
    """Read and validate the list; any problem raises ApprovedListError."""
    path = path or default_approved_path()
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        raise ApprovedListError(f"approved list unavailable: {path}") from exc
    if len(raw_bytes) > MAX_FILE_BYTES:
        raise ApprovedListError("approved list is too large")
    try:
        raw = yaml.safe_load(raw_bytes.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ApprovedListError("approved list is not valid YAML") from exc
    models = raw.get("models") if isinstance(raw, dict) else None
    if not isinstance(models, list) or len(models) > MAX_ENTRIES:
        raise ApprovedListError("approved list needs a 'models' list")
    try:
        entries = tuple(ApprovedEntry.model_validate(m) for m in models)
    except ValidationError as exc:
        raise ApprovedListError("approved list has an invalid entry") from exc
    tags = [e.tag for e in entries]
    if len(set(tags)) != len(tags):
        raise ApprovedListError("approved list names a tag twice")
    return entries


def is_approved(tag: str, role: Role, approved: Sequence[ApprovedEntry]) -> ApprovedEntry | None:
    """The entry when `tag` is approved for `role` (exact match only), else None."""
    for entry in approved:
        if entry.tag == tag and role in entry.roles:
            return entry
    return None
