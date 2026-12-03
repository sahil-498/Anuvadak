"""
generator/nlp.py
----------------
Domain classifier and spaCy NER wrapper for the Spec Engine.
Provides SpecNLP:
- classify(prompt): TF-IDF + Logistic Regression domain classifier
- extract(prompt): spaCy NER extraction of ENTITY, ROLE, FIELD terms
"""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import spacy
from generator.request_text import routing_text
from generator.model_integrity import SHIPPED_CLASSIFIER_SHA256, SHIPPED_NER_SHA256, verified_bytes
from generator.retraining import artifact_hash

try:
    from sklearn.exceptions import InconsistentVersionWarning
except ImportError:
    InconsistentVersionWarning = None  # type: ignore


class SpecNLP:
    """
    Wraps the scikit-learn domain classifier and spaCy NER model.
    """

    def __init__(
        self,
        clf_path: str | Path | None = "models/domain_clf.joblib",
        ner_path: str | Path | None = "models/ner_model",
        clf: Any = None,
        ner: Any = None,
        *,
        clf_sha256: str | None = None,
        ner_sha256: str | None = None,
    ) -> None:
        registry = Path(__file__).resolve().parent.parent / "models"
        if clf is None and ner is None and str(clf_path) == "models/domain_clf.joblib" and str(ner_path) == "models/ner_model":
            pointer_path = registry / "active.json"
            if pointer_path.exists() or pointer_path.is_symlink():
                from generator.model_registry import active_pointer
                try:
                    approved = active_pointer(registry)
                    clf_path, ner_path = approved["classifier"], approved["ner"]
                    clf_sha256, ner_sha256 = approved["classifier_sha256"], approved["ner_sha256"]
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    clf_path = ner_path = None

        if clf_path is not None:
            clf_path = Path(clf_path)
            if clf_path == Path("models/domain_clf.joblib"):
                clf_path = registry / "domain_clf.joblib"
        if ner_path is not None:
            ner_path = Path(ner_path)
            if ner_path == Path("models/ner_model"):
                ner_path = registry / "ner_model"
        if clf_path == registry / "domain_clf.joblib" and clf_sha256 is None:
            clf_sha256 = SHIPPED_CLASSIFIER_SHA256
        if ner_path == registry / "ner_model" and ner_sha256 is None:
            ner_sha256 = SHIPPED_NER_SHA256
        if clf is not None:
            self.clf = clf
        elif clf_path and clf_sha256:
            try:
                with warnings.catch_warnings():
                    if InconsistentVersionWarning is not None:
                        warnings.filterwarnings("ignore", category=InconsistentVersionWarning)
                    self.clf = joblib.load(verified_bytes(clf_path, clf_sha256))
            except Exception:
                self.clf = None
        else:
            self.clf = None

        if ner is not None:
            self.ner = ner
        elif ner_path and ner_sha256:
            try:
                if artifact_hash(Path(ner_path)) != ner_sha256:
                    raise ValueError("NER artifact hash mismatch")
                self.ner = spacy.load(str(ner_path))
            except Exception:
                self.ner = None
        else:
            self.ner = None

    @property
    def ready(self) -> bool:
        """True if the domain classifier is loaded."""
        return self.clf is not None

    @property
    def ner_ready(self) -> bool:
        """True if the spaCy NER model is loaded."""
        return self.ner is not None

    def classify(self, prompt: str) -> tuple[str | None, float]:
        """
        Predict the domain ID and probability for the given prompt.
        Returns (domain_id, confidence) or (None, 0.0) if not ready.
        """
        if not self.ready or prompt is None:
            return (None, 0.0)

        try:
            probs = self.clf.predict_proba([routing_text(prompt)])
        except Exception:
            return (None, 0.0)

        probs = np.asarray(probs)
        if probs.ndim == 2:
            if probs.shape[0] == 0 or probs.shape[1] == 0:
                return (None, 0.0)
            probs = probs[0]
        elif probs.ndim == 1:
            if len(probs) == 0:
                return (None, 0.0)
        else:
            return (None, 0.0)

        idx = int(np.argmax(probs))
        confidence = float(probs[idx])

        classes = getattr(self.clf, "classes_", getattr(self.clf, "classes", None))
        if classes is not None and len(classes) > idx:
            domain_id = classes[idx]
            if hasattr(domain_id, "item"):
                domain_id = domain_id.item()
            domain_id = str(domain_id)
        elif hasattr(self.clf, "predict"):
            try:
                pred = self.clf.predict([routing_text(prompt)])
                domain_id = pred[0]
                if hasattr(domain_id, "item"):
                    domain_id = domain_id.item()
                domain_id = str(domain_id)
            except Exception:
                domain_id = str(idx)
        else:
            domain_id = str(idx)

        return (domain_id, confidence)

    def classify_top(self, prompt: str, k: int = 2) -> list[tuple[str, float]]:
        """
        Predict top-k domain IDs and probabilities for the given prompt.
        Returns a list of (domain_id, probability) sorted descending by probability.
        If not ready or error, returns [].
        """
        if not self.ready or prompt is None or k <= 0:
            return []

        try:
            probs = self.clf.predict_proba([routing_text(prompt)])
        except Exception:
            return []

        probs = np.asarray(probs)
        if probs.ndim == 2:
            if probs.shape[0] == 0 or probs.shape[1] == 0:
                return []
            probs = probs[0]
        elif probs.ndim == 1:
            if len(probs) == 0:
                return []
        else:
            return []

        classes = getattr(self.clf, "classes_", getattr(self.clf, "classes", None))
        top_indices = np.argsort(probs)[::-1][:k]

        results: list[tuple[str, float]] = []
        for idx in top_indices:
            idx = int(idx)
            prob = float(probs[idx])
            if classes is not None and len(classes) > idx:
                domain_id = classes[idx]
                if hasattr(domain_id, "item"):
                    domain_id = domain_id.item()
                domain_id = str(domain_id)
            else:
                domain_id = str(idx)
            results.append((domain_id, prob))

        return results

    def extract(self, prompt: str) -> dict[str, list[str]]:
        """
        Extract ENTITY, ROLE, and FIELD phrases using spaCy NER.
        Returns lowercase, de-duplicated entity texts by label in order of appearance.
        If NER is not ready, returns {"ENTITY": [], "ROLE": [], "FIELD": []}.
        """
        result: dict[str, list[str]] = {"ENTITY": [], "ROLE": [], "FIELD": []}
        if not self.ner_ready or prompt is None:
            return result

        try:
            doc = self.ner(prompt)
        except Exception:
            return result

        ents = getattr(doc, "ents", doc)
        if ents is None:
            return result

        for ent in ents:
            if isinstance(ent, (tuple, list)) and len(ent) >= 2:
                text = str(ent[0])
                label = str(ent[1])
            else:
                text = getattr(ent, "text", str(ent))
                label = getattr(ent, "label_", getattr(ent, "label", ""))

            label_key = str(label).upper().strip()
            cleaned_text = str(text).strip().lower()

            if label_key in result and cleaned_text:
                if cleaned_text not in result[label_key]:
                    result[label_key].append(cleaned_text)

        return result
