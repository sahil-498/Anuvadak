"""Assert catalog routing and nearby alternatives without a live provider."""
import json
from pathlib import Path
import pytest
from tests.catalog_routing_baseline import run, CASES, ROOT

ALTERNATIVES=json.loads((ROOT/'tests/catalog_baseline_alternatives.json').read_text(encoding='utf8'))

@pytest.fixture(scope='module')
def routing_rows():
    return {row['prompt']:row for row in run(CASES+ALTERNATIVES)}

@pytest.mark.parametrize('case',CASES+ALTERNATIVES,ids=lambda x:x['id']+':'+x['prompt'])
def test_real_classifier_selects_expected_base_or_blueprint(case,routing_rows):
    row=routing_rows[case['prompt']]
    assert not row['audit']
    assert row['base']==case['id'] or row['reference']==case['id'] or (row['outcome']=='blueprint' and row['returned']==case['id'])
    assert row['outcome'] in {'blueprint','blueprint+patch','groq'}
    assert row['returned']==case['id'] and row['matches_catalog']
    if row['outcome']=='groq':
        assert row['fake_calls'][-1]=='full'
    elif row['outcome']=='blueprint+patch':
        assert row['fake_calls']==['patch']
    else:
        assert row['fake_calls']==[]
