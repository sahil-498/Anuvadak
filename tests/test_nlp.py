"""
tests/test_nlp.py
=================
Tests for generator/nlp.py (SpecNLP).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from generator.nlp import SpecNLP


class FakeClassifier:
    def __init__(self, classes: list[str], probas: list[float]):
        self.classes_ = classes
        self.probas = probas

    def predict_proba(self, X: list[str]) -> list[list[float]]:
        return [self.probas]


class FakeEntity:
    def __init__(self, text: str, label: str):
        self.text = text
        self.label_ = label


class FakeDoc:
    def __init__(self, ents: list[FakeEntity]):
        self.ents = ents


class FakeNER:
    def __init__(self, ents: list[FakeEntity]):
        self.ents = ents

    def __call__(self, text: str) -> FakeDoc:
        return FakeDoc(self.ents)


def test_injected_clf_and_ner():
    fake_clf = FakeClassifier(["bookstore", "gym"], [0.2, 0.8])
    fake_ner = FakeNER([FakeEntity("member", "ROLE"), FakeEntity("Workout", "ENTITY")])
    nlp = SpecNLP(clf=fake_clf, ner=fake_ner)

    assert nlp.ready is True
    assert nlp.ner_ready is True

    domain, conf = nlp.classify("any prompt")
    assert domain == "gym"
    assert pytest.approx(conf) == 0.8

    extracted = nlp.extract("any prompt")
    assert extracted == {
        "ENTITY": ["workout"],
        "ROLE": ["member"],
        "FIELD": [],
    }


def test_explicit_classifier_requires_verified_bytes(tmp_path, monkeypatch):
    from hashlib import sha256
    from unittest.mock import Mock
    import generator.nlp as module

    artifact = tmp_path / "classifier.joblib"
    data = b"synthetic classifier bytes"
    artifact.write_bytes(data)
    load = Mock(return_value=object())
    monkeypatch.setattr(module.joblib, "load", load)
    assert not module.SpecNLP(clf_path=artifact, ner_path=None).ready
    assert not module.SpecNLP(clf_path=artifact, ner_path=None, clf_sha256="0" * 64).ready
    load.assert_not_called()
    assert module.SpecNLP(clf_path=artifact, ner_path=None, clf_sha256=sha256(data).hexdigest()).ready
    assert load.call_args.args[0].read() == data


def test_missing_paths():
    nlp = SpecNLP(clf_path="models/nonexistent_clf.joblib", ner_path="models/nonexistent_ner")
    assert nlp.ready is False
    assert nlp.ner_ready is False
    assert nlp.classify("i need an app") == (None, 0.0)
    assert nlp.extract("i need an app") == {"ENTITY": [], "ROLE": [], "FIELD": []}


def test_classify_returns_argmax_and_confidence():
    fake_clf = FakeClassifier(["clinic", "inventory", "library"], [0.1, 0.25, 0.65])
    nlp = SpecNLP(clf=fake_clf)

    assert nlp.ready is True
    domain, conf = nlp.classify("i need a book library app")
    assert domain == "library"
    assert pytest.approx(conf) == 0.65
    assert isinstance(conf, float)


def test_extract_deduplicates_and_lowercases():
    entities = [
        FakeEntity("Trainer", "ROLE"),
        FakeEntity("TRAINER", "ROLE"),
        FakeEntity("member", "ROLE"),
        FakeEntity("Member", "ROLE"),
        FakeEntity("WorkoutPlan", "ENTITY"),
        FakeEntity("workoutplan", "ENTITY"),
        FakeEntity("Price", "FIELD"),
        FakeEntity("PRICE", "FIELD"),
        FakeEntity("duration", "FIELD"),
    ]
    fake_ner = FakeNER(entities)
    nlp = SpecNLP(ner=fake_ner)

    assert nlp.ner_ready is True
    res = nlp.extract("some gym prompt with members and trainers")
    assert res == {
        "ENTITY": ["workoutplan"],
        "ROLE": ["trainer", "member"],
        "FIELD": ["price", "duration"],
    }


def test_classify_top_returns_sorted_probabilities():
    fake_clf = FakeClassifier(["clinic", "inventory", "library"], [0.1, 0.25, 0.65])
    nlp = SpecNLP(clf=fake_clf)

    assert nlp.ready is True
    top2 = nlp.classify_top("i need a book library app", k=2)
    assert len(top2) == 2
    assert top2[0][0] == "library"
    assert pytest.approx(top2[0][1]) == 0.65
    assert top2[1][0] == "inventory"
    assert pytest.approx(top2[1][1]) == 0.25

    top1 = nlp.classify_top("i need a book library app", k=1)
    assert len(top1) == 1
    assert top1[0][0] == "library"



@pytest.mark.skipif(
    not (Path("models/domain_clf.joblib").exists() and Path("models/ner_model").exists()),
    reason="Real model files absent in models/",
)
def test_real_models():
    nlp = SpecNLP()
    assert nlp.ready is True
    domain, conf = nlp.classify("i need a gym app with members and trainers")
    assert domain == "gym"
    assert conf > 0.8
    assert isinstance(conf, float)
