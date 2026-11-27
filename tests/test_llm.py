# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

import json

import httpx
import pytest

from appcategorizer.categories import DEFAULT_CATEGORIES, Category
from appcategorizer.llm import PROVIDERS, LLMClassifier, LLMConfigError, LLMRequestError, parse_reply

from helpers import ev, mock_client, run


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for provider in PROVIDERS.values():
        for key in provider.env_keys:
            monkeypatch.delenv(key, raising=False)


def classify(classifier, reply_response, name="Slack", evidence=None):
    seen = {}

    def handler(request):
        seen["request"] = request
        return reply_response

    async def go():
        async with mock_client({("POST", classifier.base_url): handler}) as client:
            return await classifier.classify(client, name, evidence)

    return run(go()), seen["request"]


def openai_reply(text):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def test_openai_request_and_answer():
    classifier = LLMClassifier("openai", api_key="sk-test", categories=DEFAULT_CATEGORIES)
    category, request = classify(classifier, openai_reply("Communication & Collaboration"))
    body = json.loads(request.content)
    assert category == Category.COMMUNICATION
    assert request.headers["Authorization"] == "Bearer sk-test"
    assert body["model"] == "gpt-5.4-mini"
    assert "temperature" not in body  # hosted small models ignore or reject it
    assert "Communication & Collaboration" in body["messages"][0]["content"]
    assert body["messages"][1]["content"] == "Application: Slack"


@pytest.mark.parametrize("provider, model", [
    ("openai", "gpt-5.4-mini"),
    ("anthropic", "claude-haiku-5-5"),
    ("gemini", "gemini-3.5-flash-lite"),
    ("mistral", "mistral-small-latest"),
    ("deepseek", "deepseek-flash"),
])
def test_default_models_are_the_small_ones(provider, model):
    assert LLMClassifier(provider, api_key="k").model == model


def test_deepseek_turns_thinking_off():
    classifier = LLMClassifier("deepseek", api_key="d-key", categories=DEFAULT_CATEGORIES)
    _, request = classify(classifier, openai_reply("Media Creation"), name="GIMP")
    body = json.loads(request.content)
    assert str(request.url) == "https://api.deepseek.com/chat/completions"
    assert body["thinking"] == {"type": "disabled"}


def test_local_servers_get_a_fixed_temperature():
    classifier = LLMClassifier("ollama", categories=DEFAULT_CATEGORIES)
    _, request = classify(classifier, openai_reply("Others"))
    assert json.loads(request.content)["temperature"] == 0


def test_replies_split_into_blocks_are_understood():
    classifier = LLMClassifier("mistral", api_key="m-key", categories=DEFAULT_CATEGORIES)
    reply = httpx.Response(200, json={"choices": [{"message": {"content": [
        {"type": "thinking", "thinking": [{"type": "text", "text": "maybe a game"}]},
        {"type": "text", "text": "Media Creation"},
    ]}}]})
    category, _ = classify(classifier, reply, name="GIMP")
    assert category == Category.MEDIA_CREATION


def test_gemini_key_goes_in_a_header_not_the_url(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "g-key")
    classifier = LLMClassifier("gemini", categories=DEFAULT_CATEGORIES)
    _, request = classify(classifier, openai_reply("Productivity Tools"))
    assert "g-key" not in str(request.url)
    assert request.headers["Authorization"] == "Bearer g-key"
    assert str(request.url).startswith("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")


def test_anthropic_format():
    classifier = LLMClassifier("anthropic", api_key="a-key", categories=DEFAULT_CATEGORIES)
    reply = httpx.Response(200, json={"content": [{"type": "text", "text": "Media Creation"}]})
    category, request = classify(classifier, reply, name="GIMP")
    assert category == Category.MEDIA_CREATION
    assert request.headers["x-api-key"] == "a-key"
    assert json.loads(request.content)["system"].startswith("You classify software")


def test_metadata_is_included_when_given():
    classifier = LLMClassifier("ollama", categories=DEFAULT_CATEGORIES)
    evidence = [ev("flathub", "GIMP", tags=["Graphics"], texts=["Image editor"])]
    _, request = classify(classifier, openai_reply("Media Creation"), name="GIMP", evidence=evidence)
    user = json.loads(request.content)["messages"][1]["content"]
    assert "flathub (GIMP): labels: Graphics; Image editor" in user
    assert "Authorization" not in request.headers


def test_missing_key_is_a_config_error():
    with pytest.raises(LLMConfigError, match="OPENAI_API_KEY"):
        LLMClassifier("openai")


def test_custom_provider_needs_url_and_model():
    with pytest.raises(LLMConfigError, match="base URL"):
        LLMClassifier("custom", model="m")
    with pytest.raises(LLMConfigError, match="model"):
        LLMClassifier("custom", base_url="http://localhost:8000/v1")


def test_http_errors_are_explained():
    classifier = LLMClassifier("openai", api_key="bad", categories=DEFAULT_CATEGORIES)
    with pytest.raises(LLMRequestError, match="401.*check the API key.*Invalid key"):
        classify(classifier, httpx.Response(401, json={"error": {"message": "Invalid key"}}))


@pytest.mark.parametrize("reply, expected", [
    ("Media Creation", "Media Creation"),
    ("  media creation.  ", "Media Creation"),
    ('"Internet Browsers"', "Internet Browsers"),
    ("Category: Development & Programming", "Development & Programming"),
    ("<think>maybe a game?</think>\nUtilities & Maintenance", "Utilities & Maintenance"),
    ("I am not sure", "Others"),
    ("", "Others"),
    ("Internet Browsers (it is not a Productivity Tools app)", "Internet Browsers"),
    ("It edits photos, so not Communication & Collaboration.\nAnswer: Media Creation", "Media Creation"),
    ("I would say Media Creation, or maybe Productivity Tools", "Media Creation"),
    ("<think>It could be Internet Browsers, or", "Others"),  # cut off while reasoning
])
def test_parse_reply(reply, expected):
    assert parse_reply(reply, list(DEFAULT_CATEGORIES)) == expected


def test_parse_reply_matches_whole_words_only():
    assert parse_reply("Mail", ["AI", "Email"]) == "Others"
    assert parse_reply("Email", ["AI", "Email"]) == "Email"


def test_every_source_gets_into_the_prompt():
    long_text = "A long store description. " * 40
    evidence = [ev(s, "GIMP", texts=[long_text]) for s in ("flathub", "snapcraft", "apple", "microsoft", "debian")]
    evidence.append(ev("wikidata", "GIMP", tags=["raster graphics editor"]))
    prompt = LLMClassifier.user_prompt("GIMP", evidence)
    assert "wikidata (GIMP): labels: raster graphics editor" in prompt
    assert prompt.count("- ") == 6
    assert "<metadata>" in prompt and prompt.rstrip().endswith("</metadata>")


def test_the_api_key_never_follows_a_redirect():
    hosts = []

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "llm.example":
            return httpx.Response(307, headers={"Location": "https://elsewhere.example/v1/messages"})
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Media Creation"}]})

    classifier = LLMClassifier("anthropic", api_key="sk-secret", base_url="https://llm.example/v1",
                               categories=DEFAULT_CATEGORIES)

    async def go():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
            return await classifier.classify(client, "GIMP")

    with pytest.raises(LLMRequestError, match="307"):
        run(go())
    assert hosts == ["llm.example"]


def test_error_text_never_shows_the_key():
    classifier = LLMClassifier("openai", api_key="sk-secret-123", categories=DEFAULT_CATEGORIES)
    reply = httpx.Response(401, json={"error": {"message": "Incorrect API key provided: sk-secret-123"}})
    with pytest.raises(LLMRequestError) as info:
        classify(classifier, reply)
    assert "sk-secret-123" not in str(info.value)
