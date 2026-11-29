from unittest.mock import MagicMock, patch

import pytest
from groq import RateLimitError

from devreview.llm import FakeLLM, LLMResult, complete


def test_fake_llm_scripted_responses():
    llm = FakeLLM(responses=["First response", "Second response"])
    assert len(llm.history) == 0

    res1 = llm.complete(prompt="Hi", system="Sys")
    assert res1.text == "First response"
    assert res1.input_tokens > 0
    assert res1.output_tokens > 0
    assert len(llm.history) == 1
    assert llm.history[0]["prompt"] == "Hi"
    assert llm.history[0]["system"] == "Sys"

    res2 = llm.complete(prompt="Hi again")
    assert res2.text == "Second response"
    assert len(llm.history) == 2


def test_fake_llm_exhausted_responses_raises():
    llm = FakeLLM(responses=["Single"])
    llm.complete(prompt="1")
    with pytest.raises(IndexError, match="No more scripted responses"):
        llm.complete(prompt="2")


def test_complete_missing_api_key_raises(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="GROQ_API_KEY"):
        complete(prompt="Hello")


def test_complete_success_with_mocked_groq(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-fake-key")

    mock_client = MagicMock()
    mock_choice = MagicMock()
    mock_choice.message.content = "Mocked review reply"
    mock_usage = MagicMock()
    mock_usage.prompt_tokens = 42
    mock_usage.completion_tokens = 15

    mock_response = MagicMock()
    mock_response.choices = [mock_choice]
    mock_response.usage = mock_usage

    mock_client.chat.completions.create.return_value = mock_response

    with patch("devreview.llm.Groq", return_value=mock_client):
        res = complete(prompt="Check this code", system="You are a reviewer")
        assert res.text == "Mocked review reply"
        assert res.input_tokens == 42
        assert res.output_tokens == 15

    mock_client.chat.completions.create.assert_called_once_with(
        model="openai/gpt-oss-20b",
        messages=[
            {"role": "system", "content": "You are a reviewer"},
            {"role": "user", "content": "Check this code"},
        ],
    )


def test_complete_rate_limit_retry_and_backoff(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-fake-key")

    mock_client = MagicMock()
    mock_response_obj = MagicMock()
    mock_response_obj.status_code = 429
    mock_response_obj.headers = {}

    rate_limit_err = RateLimitError(
        message="Rate limit exceeded",
        response=mock_response_obj,
        body={"error": {"message": "Rate limit exceeded"}},
    )

    mock_choice = MagicMock()
    mock_choice.message.content = "Success on retry"
    mock_usage = MagicMock()
    mock_usage.prompt_tokens = 10
    mock_usage.completion_tokens = 5

    success_response = MagicMock()
    success_response.choices = [mock_choice]
    success_response.usage = mock_usage

    # Fails twice with 429, succeeds on 3rd attempt
    mock_client.chat.completions.create.side_effect = [
        rate_limit_err,
        rate_limit_err,
        success_response,
    ]

    with patch("devreview.llm.Groq", return_value=mock_client):
        with patch("devreview.llm.time.sleep") as mock_sleep:
            res = complete(prompt="Retry test")
            assert res.text == "Success on retry"
            assert mock_sleep.call_count == 2
            # Exponential backoff checks: first sleep should be base (e.g. 1.0s or 2.0s), second should be doubled
            sleep_args = [call.args[0] for call in mock_sleep.call_args_list]
            assert sleep_args[1] > sleep_args[0]


def test_complete_rate_limit_exhausted_raises(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-fake-key")

    mock_client = MagicMock()
    mock_response_obj = MagicMock()
    mock_response_obj.status_code = 429
    mock_response_obj.headers = {}

    rate_limit_err = RateLimitError(
        message="Rate limit exceeded",
        response=mock_response_obj,
        body={"error": {"message": "Rate limit exceeded"}},
    )

    mock_client.chat.completions.create.side_effect = rate_limit_err

    with patch("devreview.llm.Groq", return_value=mock_client):
        with patch("devreview.llm.time.sleep") as mock_sleep:
            with pytest.raises(RateLimitError):
                complete(prompt="Retry test", max_retries=3)
            assert mock_sleep.call_count == 3


@pytest.mark.live
def test_live_groq_complete():
    """Live integration test against the real Groq API.

    Requires GROQ_API_KEY set in environment.
    Excluded from `make verify` by `addopts = "-q -m 'not live'"`.
    """
    res = complete(prompt="Reply with exactly 'OK'", system="You are a test.")
    assert isinstance(res, LLMResult)
    assert len(res.text) > 0
    assert res.input_tokens > 0
    assert res.output_tokens > 0
