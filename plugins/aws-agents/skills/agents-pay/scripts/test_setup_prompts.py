"""Tests for interactive setup prompt defaults."""

import os
import sys

import pytest


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agents_pay_admin as module


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("", False),
        ("n", False),
        ("no", False),
        ("maybe", False),
        ("1", False),
        ("y", True),
        ("YES", True),
        ("  y  ", True),
    ],
)
def test_return_body_requires_explicit_opt_in(monkeypatch, answer, expected):
    monkeypatch.setattr("builtins.input", lambda _question: answer)
    assert module.prompt_return_body() is expected


def test_return_body_prompt_shows_withhold_default(monkeypatch):
    questions = []

    def fake_input(question):
        questions.append(question)
        return ""

    monkeypatch.setattr("builtins.input", fake_input)
    module.prompt_return_body()
    assert questions == ["Return paid response body to the agent? (y/N) [n]: "]
