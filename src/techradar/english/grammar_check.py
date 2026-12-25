"""Offline LanguageTool grammar checking adapter with deterministic fallback (Phase 6 Task 4).

Security invariants (SEC-05, SEC-07, SEC-17):
- Only connects to the internal LanguageTool service on port 8010 (`http://languagetool:8010`
  or `http://languagetool.tools:8010` / loopback `:8010`). External URLs, non-HTTP schemes,
  unexpected ports (SSRF to internal services), credentials, and redirects are rejected.
- Input payloads are strictly bounded (`MAX_TEXT_CHARS = 5000`), timeouts are enforced on
  every request (`DEFAULT_TIMEOUT_S = 5.0`), and response bodies are size-capped.
- When LanguageTool is unreachable or times out, `LanguageToolClient` logs a warning without
  echoing user text and degrades safely to the deterministic offline rule checker.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict

from techradar.practice.grammar import GrammarRule

if TYPE_CHECKING:
    import httpx

logger = logging.getLogger(__name__)

DEFAULT_LANGUAGETOOL_URL = "http://languagetool:8010"
ALLOWED_LANGUAGETOOL_HOSTS: frozenset[str] = frozenset(
    {"languagetool", "languagetool.tools", "127.0.0.1", "localhost"}
)
ALLOWED_LANGUAGETOOL_PORT = 8010
MAX_TEXT_CHARS = 5_000
MAX_RESPONSE_BYTES = 262_144
MAX_ISSUES = 100
DEFAULT_TIMEOUT_S = 5.0
MAX_TIMEOUT_S = 30.0

_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$")

RULE_MAP: dict[str, GrammarRule] = {
    "EN_A_VS_AN": GrammarRule.ARTICLES,
    "A_UNCOUNTABLE": GrammarRule.ARTICLES,
    "THE_SUPERLATIVE": GrammarRule.ARTICLES,
    "HE_VERB_AGR": GrammarRule.SUBJECT_VERB,
    "PERS_PRONOUN_AGREEMENT": GrammarRule.PRONOUNS,
    "PRP_": GrammarRule.PRONOUNS,
    "TENSE_": GrammarRule.TENSE,
    "PREPOSITION_": GrammarRule.PREPOSITIONS,
    "MODIFIERS_": GrammarRule.MODIFIERS,
    "PARALLELISM_": GrammarRule.PARALLELISM,
    "VOICE_": GrammarRule.VOICE,
    "NARRATION_": GrammarRule.NARRATION,
    "CONJUNCTIONS_": GrammarRule.CONJUNCTIONS,
}

_CONSONANT_SOUND_VOWELS: frozenset[str] = frozenset(
    {
        "euro",
        "europe",
        "european",
        "ewe",
        "one",
        "once",
        "unicorn",
        "uniform",
        "union",
        "unique",
        "unit",
        "united",
        "unity",
        "universal",
        "universe",
        "university",
        "usage",
        "use",
        "useful",
        "user",
        "usual",
        "utility",
    }
)
_SILENT_H_WORDS: frozenset[str] = frozenset(
    {"heir", "heirloom", "honest", "honestly", "honesty", "honor", "honour", "hour", "hourly"}
)

_RE_A_VOWEL = re.compile(r"\b(a)\s+([aeiou][a-z]{1,30})\b", re.IGNORECASE)
_RE_AN_CONSONANT = re.compile(r"\b(an)\s+([bcdfghjklmnpqrstvwxyz][a-z]{1,30})\b", re.IGNORECASE)
_RE_SUBJ_VERB = re.compile(
    r"\b(?:(I)\s+(has|is)|(he|she|it)\s+(have|are|were|do)|(they|we)\s+(is|was|has))\b",
    re.IGNORECASE,
)
_RE_PREP_REDUNDANT = re.compile(
    r"\b(discuss\s+about|return\s+back|revert\s+back|comprise\s+of)\b",
    re.IGNORECASE,
)
_RE_REPEAT_WORD = re.compile(r"\b([a-z]{2,20})\s+\1\b", re.IGNORECASE)


def validate_languagetool_url(base_url: str) -> str:
    """Validate that `base_url` targets only the internal LanguageTool service on port 8010."""
    parsed = urlsplit(base_url.strip())
    if parsed.scheme != "http":
        raise ValueError(f"LanguageTool URL must use internal http scheme: {base_url!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("LanguageTool URL must not contain credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("LanguageTool URL must not contain query or fragment")
    if parsed.path not in ("", "/"):
        raise ValueError(f"LanguageTool URL must not contain a base path: {parsed.path!r}")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_LANGUAGETOOL_HOSTS:
        raise ValueError(
            f"SEC-05: LanguageTool host {host!r} is not an approved internal LanguageTool host"
        )
    if parsed.port != ALLOWED_LANGUAGETOOL_PORT:
        raise ValueError(
            f"SEC-05: LanguageTool port must be {ALLOWED_LANGUAGETOOL_PORT}, got {parsed.port!r}"
        )
    return f"http://{host}:{parsed.port}"


def _validate_language(language: str) -> str:
    if not _LANG_RE.fullmatch(language):
        raise ValueError(f"Invalid LanguageTool language tag: {language!r}")
    return language


def _map_rule_id(rule_id: str) -> GrammarRule | None:
    if rule_id in RULE_MAP:
        return RULE_MAP[rule_id]
    for prefix, rule in RULE_MAP.items():
        if rule_id.startswith(prefix):
            return rule
    return None


class GrammarIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    message: str
    offset: int
    length: int
    replacements: list[str]
    category: str
    rule: GrammarRule | None = None


def rule_check_grammar(text: str) -> list[GrammarIssue]:
    """Deterministic offline grammar fallback when the LanguageTool container is unreachable."""
    capped = text[:MAX_TEXT_CHARS]
    if not capped.strip():
        return []

    issues: list[GrammarIssue] = []

    for m in _RE_A_VOWEL.finditer(capped):
        following = m.group(2).lower()
        if following in _CONSONANT_SOUND_VOWELS:
            continue
        issues.append(
            GrammarIssue(
                rule_id="EN_A_VS_AN",
                message="Use 'an' instead of 'a' before a vowel sound.",
                offset=m.start(1),
                length=len(m.group(1)),
                replacements=["an"],
                category="Grammar",
                rule=GrammarRule.ARTICLES,
            )
        )

    for m in _RE_AN_CONSONANT.finditer(capped):
        following = m.group(2).lower()
        if following in _SILENT_H_WORDS:
            continue
        issues.append(
            GrammarIssue(
                rule_id="EN_A_VS_AN",
                message="Use 'a' instead of 'an' before a consonant sound.",
                offset=m.start(1),
                length=len(m.group(1)),
                replacements=["a"],
                category="Grammar",
                rule=GrammarRule.ARTICLES,
            )
        )

    for m in _RE_SUBJ_VERB.finditer(capped):
        issues.append(
            GrammarIssue(
                rule_id="HE_VERB_AGR",
                message="Possible subject-verb agreement error.",
                offset=m.start(),
                length=m.end() - m.start(),
                replacements=[],
                category="Grammar",
                rule=GrammarRule.SUBJECT_VERB,
            )
        )

    for m in _RE_PREP_REDUNDANT.finditer(capped):
        phrase = m.group(1).lower()
        suggestion = phrase.split()[0]
        issues.append(
            GrammarIssue(
                rule_id="PREPOSITION_REDUNDANT",
                message=f"Avoid redundant preposition in '{m.group(1)}'.",
                offset=m.start(),
                length=m.end() - m.start(),
                replacements=[suggestion],
                category="Grammar",
                rule=GrammarRule.PREPOSITIONS,
            )
        )

    for m in _RE_REPEAT_WORD.finditer(capped):
        issues.append(
            GrammarIssue(
                rule_id="MODIFIERS_REPEAT",
                message=f"Possible repeated word '{m.group(1)}'.",
                offset=m.start(),
                length=m.end() - m.start(),
                replacements=[m.group(1)],
                category="Style",
                rule=GrammarRule.MODIFIERS,
            )
        )

    issues.sort(key=lambda item: (item.offset, item.rule_id))
    return issues[:MAX_ISSUES]


async def check_grammar(
    client: httpx.AsyncClient,
    base_url: str,
    text: str,
    language: str = "en-GB",
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> list[GrammarIssue]:
    """Check text grammar via the internal LanguageTool HTTP API (`/v2/check`)."""
    normalized_base = validate_languagetool_url(base_url)
    lang = _validate_language(language)
    if timeout_s <= 0 or timeout_s > MAX_TIMEOUT_S:
        raise ValueError(f"timeout_s must be in (0, {MAX_TIMEOUT_S}], got {timeout_s}")

    capped_text = text[:MAX_TEXT_CHARS]
    if not capped_text.strip():
        return []

    url = f"{normalized_base}/v2/check"
    resp = await client.post(
        url,
        data={"text": capped_text, "language": lang},
        timeout=timeout_s,
        follow_redirects=False,
    )
    resp.raise_for_status()
    if len(resp.content) > MAX_RESPONSE_BYTES:
        raise ValueError(f"LanguageTool response exceeded {MAX_RESPONSE_BYTES} bytes")

    data: Any = resp.json()
    if not isinstance(data, dict):
        raise ValueError("LanguageTool returned a non-object JSON payload")

    raw_matches = data.get("matches", [])
    if not isinstance(raw_matches, list):
        raise ValueError("LanguageTool 'matches' field must be a list")

    issues: list[GrammarIssue] = []
    for match in raw_matches[:MAX_ISSUES]:
        if not isinstance(match, dict):
            continue
        r_info = match.get("rule") if isinstance(match.get("rule"), dict) else {}
        rid = str(r_info.get("id", ""))[:120]
        msg = str(match.get("message", ""))[:300]
        off = max(0, int(match.get("offset", 0)))
        length = max(0, int(match.get("length", 0)))
        raw_repls = match.get("replacements") if isinstance(match.get("replacements"), list) else []
        repls = [str(r.get("value", ""))[:120] for r in raw_repls if isinstance(r, dict)][:3]
        cat_info = r_info.get("category") if isinstance(r_info.get("category"), dict) else {}
        cat = str(cat_info.get("name", "Grammar"))[:80]
        rule = _map_rule_id(rid)

        issues.append(
            GrammarIssue(
                rule_id=rid,
                message=msg,
                offset=off,
                length=length,
                replacements=repls,
                category=cat,
                rule=rule,
            )
        )
    return issues


def top_rule(issues: Sequence[GrammarIssue]) -> GrammarRule | None:
    """Find the most frequently violated mapped GrammarRule."""
    mapped_rules = [i.rule for i in issues if i.rule is not None]
    if not mapped_rules:
        return None
    counts = Counter(mapped_rules)
    return counts.most_common(1)[0][0]


class GrammarChecker(Protocol):
    """What the voice and writing code need from LanguageTool; tests pass a fake."""

    async def check(self, text: str) -> list[GrammarIssue]: ...


class LanguageToolClient:
    """Internal LanguageTool client (`http://languagetool:8010/v2/check`) behind `GrammarChecker`.

    Enforces internal-only URL validation, strict timeout, bounded payloads, zero outbound
    internet, and safe fallback to the deterministic offline rule checker on outage.
    """

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        base_url: str = DEFAULT_LANGUAGETOOL_URL,
        language: str = "en-GB",
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        fallback: Callable[[str], list[GrammarIssue]] | None = rule_check_grammar,
    ) -> None:
        self._client = client
        self._base_url = validate_languagetool_url(base_url)
        self._language = _validate_language(language)
        if timeout_s <= 0 or timeout_s > MAX_TIMEOUT_S:
            raise ValueError(f"timeout_s must be in (0, {MAX_TIMEOUT_S}], got {timeout_s}")
        self._timeout_s = timeout_s
        self._fallback = fallback

    @property
    def base_url(self) -> str:
        return self._base_url

    async def check(self, text: str) -> list[GrammarIssue]:
        import httpx

        capped = text[:MAX_TEXT_CHARS]
        if not capped.strip():
            return []
        try:
            if self._client is not None:
                return await check_grammar(
                    self._client,
                    self._base_url,
                    capped,
                    self._language,
                    timeout_s=self._timeout_s,
                )
            async with httpx.AsyncClient(
                timeout=self._timeout_s,
                trust_env=False,
                follow_redirects=False,
            ) as owned_client:
                return await check_grammar(
                    owned_client,
                    self._base_url,
                    capped,
                    self._language,
                    timeout_s=self._timeout_s,
                )
        except (httpx.HTTPError, OSError, TimeoutError, ValueError) as exc:
            logger.warning(
                "LanguageTool check failed (%s); falling back to offline rule checker",
                type(exc).__name__,
            )
            if self._fallback is not None:
                return self._fallback(capped)
            return []
