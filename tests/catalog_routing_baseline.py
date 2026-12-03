"""Shipped-catalog routing baseline; fake provider and temporary state only."""
import json, logging, re, socket, tempfile
from pathlib import Path
from unittest.mock import patch
from generator import llm
from generator.domains import CLASSIFIER_DOMAINS
from generator.engine import load_blueprints, TfidfFallback
from generator.nlp import SpecNLP
from generator.validation import audit_blueprint

ROOT=Path(__file__).resolve().parent.parent
CASES=json.loads((ROOT/'tests/catalog_baseline_cases.json').read_text(encoding='utf8'))

class Capture(logging.Handler):
    def __init__(self): super().__init__(); self.rows=[]
    def emit(self,record): self.rows.append(record.getMessage())

def run(cases=CASES, *, nlp=None):
    bps=load_blueprints()
    if nlp is None:
        nlp=SpecNLP(clf_path=ROOT/'models/domain_clf.joblib',ner_path=ROOT/'models/ner_model')
    assert nlp.ready and nlp.ner_ready and set(nlp.clf.classes_)==set(CLASSIFIER_DOMAINS)
    retrieval=TfidfFallback(bps)
    capture=Capture(); llm.logger.addHandler(capture); level=llm.logger.level; llm.logger.setLevel(logging.DEBUG)
    def block(*a,**k): raise AssertionError('network or dotenv access')
    try:
        with tempfile.TemporaryDirectory() as d, patch.dict('os.environ',{'HIGH_THRESHOLD':'.8','LOW_THRESHOLD':'.3','TFIDF_MIN':'.1'}), patch.object(llm,'load_dotenv',block), patch.object(socket.socket,'connect',block), patch.object(socket,'create_connection',block):
            for index, case in enumerate(cases):
                capture.rows.clear(); calls=[]
                case_root = Path(d) / str(index)
                def fake(*args,**kwargs):
                    full=bool(kwargs.get('messages')); calls.append('full' if full else 'patch')
                    raw=json.dumps(bps[case['id']].spec.model_dump() if full else {'ops':[]})
                    return llm.ProviderResult(raw=raw,provider='fake',tokens=0,model='fake',usage_complete=True)
                with patch.object(llm,'_call_providers',fake):
                    try:
                        spec,info=llm.generate_spec(case['prompt'],'midnight',nlp=nlp,providers=[],blueprints=bps,
                            cache_dir=case_root/'cache',stats_file=case_root/'stats',candidates_dir=case_root/'candidates')
                        result=info['source']; actual=next((bid for bid,bp in bps.items() if bp.spec.app_name==spec.app_name),spec.app_name)
                        matches_catalog = spec == bps[case['id']].spec
                    except llm.SpecError as exc:
                        result='mock_failed'; actual=None; matches_catalog=False
                decisions=[s for s in capture.rows if 'Routing decision' in s]
                base=None
                if decisions:
                    m=re.search(r'chosen_base=([a-z0-9_]+|None)', decisions[-1]); base=m.group(1) if m else None
                    if base=='None': base=None
                refs=[s.rsplit(': ',1)[-1] for s in capture.rows if 'Full-spec reference blueprint:' in s]
                yield {**case,'classifier':nlp.classify(case['prompt'])[0], 'retrieval':retrieval.best(case['prompt'])[0],
                       'base':base,'reference':refs[-1] if refs else None,'outcome':result,'returned':actual,'matches_catalog':matches_catalog,'fake_calls':calls,
                       'audit':audit_blueprint(json.loads((ROOT/'blueprints'/f"{case['id']}.json").read_text(encoding='utf8')),case['id'])}
    finally:
        llm.logger.removeHandler(capture); llm.logger.setLevel(level)

if __name__=='__main__': print(json.dumps(list(run()),indent=2))
