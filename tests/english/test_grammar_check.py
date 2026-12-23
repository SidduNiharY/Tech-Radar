from __future__ import annotations

import httpx
import pytest
import respx

from techradar.english.grammar_check import (
    DEFAULT_LANGUAGETOOL_URL,
    MAX_RESPONSE_BYTES,
    LanguageToolClient,
    check_grammar,
    rule_check_grammar,
    top_rule,
    validate_languagetool_url,
)
from techradar.practice.grammar import GrammarRule

BASE = "http://languagetool.tools:8010"

LT_FIXTURE = {
    "software": {"name": "LanguageTool", "version": "6.0"},
    "matches": [
        {
            "message": "Use 'a' instead of 'an' before consonant sounds.",
            "offset": 6,
            "length": 2,
            "replacements": [{"value": "a"}],
            "rule": {
                "id": "EN_A_VS_AN",
                "category": {"name": "Miscellaneous"},
            },
        },
        {
            "message": "Subject-verb agreement error.",
            "offset": 0,
            "length": 5,
            "replacements": [{"value": "He has"}],
            "rule": {
                "id": "HE_VERB_AGR",
                "category": {"name": "Grammar"},
            },
        },
    ],
}


@pytest.mark.asyncio
async def test_check_grammar_parses_fixture() -> None:
    async with respx.mock:
        respx.post(f"{BASE}/v2/check").respond(json=LT_FIXTURE)
        async with httpx.AsyncClient() as client:
            issues = await check_grammar(client, BASE, "I has a apple")
            assert {i.rule for i in issues} == {
                GrammarRule.ARTICLES,
                GrammarRule.SUBJECT_VERB,
            }
            assert issues[0].message.startswith("Use 'a' instead")
            assert issues[0].replacements == ["a"]


@pytest.mark.asyncio
async def test_text_capped() -> None:
    async with respx.mock:
        route = respx.post(f"{BASE}/v2/check").respond(json={"matches": []})
        async with httpx.AsyncClient() as client:
            long_text = "a" * 6000
            await check_grammar(client, BASE, long_text)
            assert route.called
            sent_text = route.calls.last.request.read().decode("utf-8")
            # Should contain at most 5000 'a's
            assert "a" * 5000 in sent_text
            assert "a" * 5001 not in sent_text


@pytest.mark.asyncio
async def test_top_rule() -> None:
    async with respx.mock:
        respx.post(f"{BASE}/v2/check").respond(json=LT_FIXTURE)
        async with httpx.AsyncClient() as client:
            issues = await check_grammar(client, BASE, "Sample text")
            best = top_rule(issues)
            assert best in (GrammarRule.ARTICLES, GrammarRule.SUBJECT_VERB)
            assert top_rule([]) is None


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://api.languagetool.org/v2",
        "https://languagetool:8010",
        "http://evil.example:8010",
        "http://169.254.169.254:8010",
        "http://ollama:11434",
        "http://languagetool:9999",
        "http://user:pass@languagetool:8010",
        "http://languagetool:8010/extra",
        "http://languagetool:8010?q=1",
    ],
)
def test_validate_languagetool_url_rejects_external_or_non_8010(bad_url: str) -> None:
    with pytest.raises(ValueError):
        validate_languagetool_url(bad_url)
    with pytest.raises(ValueError):
        LanguageToolClient(base_url=bad_url)


@pytest.mark.asyncio
async def test_languagetool_client_uses_default_internal_endpoint() -> None:
    async with respx.mock:
        route = respx.post(f"{DEFAULT_LANGUAGETOOL_URL}/v2/check").respond(json=LT_FIXTURE)
        async with httpx.AsyncClient() as http:
            lt = LanguageToolClient(http)
            issues = await lt.check("I has a apple")
    assert route.called
    assert len(issues) == 2


@pytest.mark.asyncio
async def test_languagetool_client_falls_back_on_connection_error_and_timeout() -> None:
    async with respx.mock:
        respx.post(f"{DEFAULT_LANGUAGETOOL_URL}/v2/check").mock(
            side_effect=httpx.ConnectError("connection refused")
        )
        async with httpx.AsyncClient() as http:
            lt = LanguageToolClient(http, DEFAULT_LANGUAGETOOL_URL, timeout_s=2.0)
            issues = await lt.check("I has a apple and we discuss about the the plan.")
    rules = {i.rule for i in issues}
    assert GrammarRule.ARTICLES in rules
    assert GrammarRule.SUBJECT_VERB in rules
    assert GrammarRule.PREPOSITIONS in rules
    assert GrammarRule.MODIFIERS in rules

    async with respx.mock:
        respx.post(f"{DEFAULT_LANGUAGETOOL_URL}/v2/check").mock(
            side_effect=httpx.ReadTimeout("timed out")
        )
        async with httpx.AsyncClient() as http:
            lt = LanguageToolClient(http, DEFAULT_LANGUAGETOOL_URL, timeout_s=1.0)
            issues = await lt.check("She have an book.")
    assert {i.rule for i in issues} == {GrammarRule.SUBJECT_VERB, GrammarRule.ARTICLES}


@pytest.mark.asyncio
async def test_languagetool_client_rejects_oversized_response_and_falls_back() -> None:
    oversized = b'{"matches": [' + b" " * (MAX_RESPONSE_BYTES + 10) + b"]}"
    async with respx.mock:
        respx.post(f"{DEFAULT_LANGUAGETOOL_URL}/v2/check").respond(
            status_code=200,
            content=oversized,
            headers={"content-type": "application/json"},
        )
        async with httpx.AsyncClient() as http:
            lt = LanguageToolClient(http)
            issues = await lt.check("He have a apple")
    assert {i.rule for i in issues} == {GrammarRule.SUBJECT_VERB, GrammarRule.ARTICLES}


def test_rule_check_grammar_respects_phonetic_exceptions() -> None:
    clean = "It is a university project that takes an hour and a European union grant."
    assert rule_check_grammar(clean) == []
    assert rule_check_grammar("   ") == []
