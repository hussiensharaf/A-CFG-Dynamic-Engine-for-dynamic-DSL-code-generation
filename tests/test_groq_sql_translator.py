import json
from urllib.error import HTTPError

import pytest

from app.ai_assistant import groq_sql_translator as translator
from app.core.result_monad import Success
from app.etl.controllers import compile_to_python


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return self.payload

    def close(self):
        pass


def test_missing_key_is_reported_without_calling_groq(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(translator, "load_dotenv", lambda **_: None)
    monkeypatch.setattr(
        translator,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("Groq should not be called"),
    )

    with pytest.raises(translator.GroqTranslationError, match="GROQ_API_KEY"):
        translator.translate_sql_request("show all rows from {csv:a.csv}")


def test_translation_sends_key_and_returns_queryflow_dsl(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "test-model")
    monkeypatch.setattr(translator, "load_dotenv", lambda **_: None)
    captured = {}

    def fake_urlopen(request, timeout):
        captured["authorization"] = request.get_header("Authorization")
        captured["user_agent"] = request.get_header("User-agent")
        captured["timeout"] = timeout
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": "```sql\nSELECT * FROM {csv:a.csv};\n```"
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(translator, "urlopen", fake_urlopen)
    query = translator.translate_sql_request("Show all rows from a.csv")

    assert query == "SELECT * FROM {csv:a.csv};"
    assert captured["authorization"] == "Bearer test-key"
    assert captured["user_agent"] == "Mozilla/5.0"
    assert captured["timeout"] == 45
    assert captured["body"]["model"] == "test-model"
    assert isinstance(compile_to_python(query), Success)


def test_gee_editor_context_is_passed_to_groq(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(translator, "load_dotenv", lambda **_: None)
    captured = {}

    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": (
                                "SELECT * FROM {gee:p|A/B|2024-01-01|2024-01-31|AREA(farm)} "
                                "LIMIT 1;"
                            )
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(translator, "urlopen", fake_urlopen)
    editor_query = (
        "AREA farm = CIRCLE((31,30),500);\n"
        "SELECT * FROM {gee:p|A/B|2024-01-01|2024-01-31|AREA(farm)};"
    )
    context = translator.extract_gee_context(editor_query)
    translated = translator.translate_sql_request(
        "show the first row only", query_context=context
    )

    request = captured["body"]["messages"][1]["content"]
    assert "{gee:p|A/B|2024-01-01|2024-01-31|AREA(farm)}" in request
    assert "AREA farm = CIRCLE((31,30),500);" in request
    assert "show the first row only" in request
    assert "{gee:p|A/B|2024-01-01|2024-01-31|AREA(farm)}" in translated
    assert translated.startswith("AREA farm = CIRCLE((31,30),500);")
    assert isinstance(compile_to_python(translated), Success)


def test_gee_context_ignores_local_datasources():
    assert translator.extract_gee_context(
        "SELECT * FROM {csv:a.csv};"
    ) == ""


def test_previous_groq_model_is_used_by_default(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setattr(translator, "load_dotenv", lambda **_: None)
    captured = {}

    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(
            {"choices": [{"message": {"content": "SELECT * FROM {csv:a.csv};"}}]}
        )

    monkeypatch.setattr(translator, "urlopen", fake_urlopen)
    translator.translate_sql_request("Show all rows")

    assert captured["body"]["model"] == "llama-3.3-70b-versatile"


def test_groq_http_error_is_reported_without_exposing_key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "secret-key")
    monkeypatch.setattr(translator, "load_dotenv", lambda **_: None)

    def fail_request(*_args, **_kwargs):
        raise HTTPError(
            translator._API_URL,
            403,
            "Forbidden",
            hdrs=None,
            fp=FakeResponse({"error": {"message": "request blocked"}}),
        )

    monkeypatch.setattr(translator, "urlopen", fail_request)
    with pytest.raises(translator.GroqTranslationError) as error:
        translator.translate_sql_request("Show rows")

    assert "403" in str(error.value)
    assert "request blocked" in str(error.value)
    assert "secret-key" not in str(error.value)


def test_groq_http_error_includes_plain_text_response_body(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(translator, "load_dotenv", lambda **_: None)

    def fail_request(*_args, **_kwargs):
        raise HTTPError(
            translator._API_URL,
            403,
            "Forbidden",
            hdrs=None,
            fp=FakeResponse("Access denied by edge policy: code 1010"),
        )

    monkeypatch.setattr(translator, "urlopen", fail_request)
    with pytest.raises(translator.GroqTranslationError) as error:
        translator.translate_sql_request("Show rows")

    assert "403" in str(error.value)
    assert "code 1010" in str(error.value)


def test_empty_translation_is_rejected(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(translator, "load_dotenv", lambda **_: None)
    monkeypatch.setattr(
        translator,
        "urlopen",
        lambda *_args, **_kwargs: FakeResponse(
            {"choices": [{"message": {"content": "  "}}]}
        ),
    )

    with pytest.raises(translator.GroqTranslationError, match="empty query"):
        translator.translate_sql_request("Show rows")


def test_blank_prompt_is_rejected_before_loading_configuration(monkeypatch):
    monkeypatch.setattr(
        translator,
        "load_dotenv",
        lambda **_: pytest.fail("Configuration should not be loaded"),
    )

    with pytest.raises(translator.GroqTranslationError, match="Enter a SQL query"):
        translator.translate_sql_request("  ")
