"""Reproducible offline routing probe; never invokes a provider."""
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from unittest.mock import patch

from generator import llm
from generator.engine import TfidfFallback, load_blueprints
from generator.nlp import SpecNLP

ROOT = Path(__file__).resolve().parent.parent
CASES = json.loads((ROOT / 'tests/maintenance_routing_cases.json').read_text(encoding='utf-8'))

class StopBeforeProvider(BaseException):
    pass

class LogCapture(logging.Handler):
    def __init__(self):
        super().__init__(); self.messages = []
    def emit(self, record):
        self.messages.append(record.getMessage())

def probe():
    nlp = SpecNLP(clf_path=ROOT / 'models/domain_clf.joblib', ner_path=ROOT / 'models/ner_model')
    if not nlp.ready or not nlp.ner_ready:
        raise RuntimeError('Shipped classifier and NER must both load for this probe')
    bps = load_blueprints(); retrieval = TfidfFallback(bps)
    handler = LogCapture(); llm.logger.addHandler(handler); old = llm.logger.level; llm.logger.setLevel(logging.DEBUG)
    try:
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'HIGH_THRESHOLD':'0.8','LOW_THRESHOLD':'0.3','TFIDF_MIN':'0.1'}), patch.object(llm, '_call_providers', side_effect=StopBeforeProvider), patch.object(llm, 'load_dotenv', side_effect=AssertionError('dotenv must not load')):
            for case in CASES:
                handler.messages.clear(); clf, confidence = nlp.classify(case['prompt']); retrieved, similarity = retrieval.best(case['prompt'])
                try:
                    spec, info = llm.generate_spec(case['prompt'], 'midnight', nlp=nlp, providers=[], blueprints=bps,
                        cache_dir=Path(folder)/case['id']/'cache', stats_file=Path(folder)/case['id']/'stats', candidates_dir=Path(folder)/case['id']/'candidates')
                    chosen = next((key for key, value in bps.items() if value.spec.app_name == spec.app_name), spec.app_name)
                    outcome = info['source']
                except StopBeforeProvider:
                    lines = [line for line in handler.messages if 'Routing decision inputs:' in line]
                    if not lines: raise AssertionError('Routing decision was not logged')
                    match = re.search(r'chosen_base=(\S+)', lines[-1]); chosen = match.group(1); outcome = 'provider-required'
                yield {**case, 'classifier': clf, 'classifier_score':round(confidence, 3), 'retrieval':retrieved, 'retrieval_score':round(similarity, 3), 'base':chosen, 'outcome':outcome}
    finally:
        llm.logger.removeHandler(handler); llm.logger.setLevel(old)

if __name__ == '__main__':
    print(json.dumps(list(probe()), indent=2))
