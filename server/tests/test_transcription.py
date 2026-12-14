from types import SimpleNamespace

import pytest

from app import main


@pytest.fixture
def engine(monkeypatch):
    class Engine:
        segments = [SimpleNamespace(text=" Synthetic test speech. ")]

        def transcribe(self, path, **options):
            self.options = options
            return iter(self.segments), SimpleNamespace(duration=5.0, language=options["language"])

    engine = Engine()
    monkeypatch.setattr(main.engine, "_model", engine)
    monkeypatch.setattr(main.engine, "_loaded", True)
    monkeypatch.setattr(main.engine, "_resolution", None)
    monkeypatch.setattr(main.config, "INITIAL_PROMPT", "")
    monkeypatch.setattr(main.config, "HOTWORDS", None)
    monkeypatch.setattr(main.config, "LANGUAGE", "fa")
    return engine


@pytest.mark.parametrize("language, expected", [(None, "fa"), ("fa", "fa"), ("en", "en")])
def test_dictation_uses_speech_detection_without_reinforcing_prior_output(engine, language, expected):
    text, duration, detected = main.run_transcribe("synthetic.audio", language)
    assert engine.options["vad_filter"] is True
    assert engine.options["condition_on_previous_text"] is False
    assert engine.options["language"] == expected
    assert "initial_prompt" not in engine.options
    assert "hotwords" not in engine.options
    assert (text, duration, detected) == ("Synthetic test speech.", 5.0, expected)


def test_an_empty_speech_result_does_not_insert_template_text(engine):
    engine.segments = []
    assert main.run_transcribe("silent.audio", "fa") == ("", 5.0, "fa")


def test_explicitly_configured_vocabulary_hints_are_still_supported(engine, monkeypatch):
    monkeypatch.setattr(main.config, "INITIAL_PROMPT", "Optional evaluated context")
    monkeypatch.setattr(main.config, "HOTWORDS", "example vocabulary")
    main.run_transcribe("synthetic.audio", "en")
    assert engine.options["initial_prompt"] == "Optional evaluated context"
    assert engine.options["hotwords"] == "example vocabulary"


def test_legitimate_medical_terms_and_spoken_repetitions_are_preserved(engine):
    phrase = "شرح حال، تشخیص، دارو"
    engine.segments = [SimpleNamespace(text=phrase), SimpleNamespace(text=phrase)]
    text, _, _ = main.run_transcribe("synthetic.audio", "fa")
    assert text == f"{phrase} {phrase}"
