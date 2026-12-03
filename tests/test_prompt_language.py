import json
import pytest
from generator.prompt_language import InterpretationError, normalize_prompt


@pytest.mark.parametrize('locale,prompt', [
    ('hi', 'पुस्तकालय में Book रखें, १० प्रतियां; सदस्य मिटा नहीं सकते।'),
    ('mr', 'ग्रंथालयात Book ठेवा, १० प्रती; सदस्य हटवू शकत नाहीत.'),
    ('gu', 'લાઇબ્રેરીમાં Book રાખો, ૧૦ નકલો; સભ્યો કાઢી ન શકે.'),
    ('ta', 'நூலகத்தில் Book, ௧௦ பிரதிகள்; உறுப்பினர்கள் நீக்க முடியாது.'),
    ('te', 'లైబ్రరీలో Book, ౧౦ ప్రతులు; సభ్యులు తొలగించలేరు.'),
])
def test_native_and_mixed_language_uses_fake_interpreter(locale, prompt):
    seen = []
    def fake(system, user):
        seen.append((system, json.loads(user)))
        return json.dumps({'interpretation': 'Keep Book in the library with 10 copies; members cannot delete.', 'uncertainties': []})
    result = normalize_prompt(prompt, locale, provider_call=fake)
    assert result == 'Keep Book in the library with 10 copies; members cannot delete.'
    assert seen[0][1]['request'] == prompt
    assert all(term in seen[0][0] for term in ('negations', 'permissions', 'relationships', 'Do not add'))


@pytest.mark.parametrize('payload', [
    '{"interpretation":"Book 10", "uncertainties":["Permission unclear"]}',
    '{"interpretation":"Book 11", "uncertainties":[]}',
    '{"interpretation":"Other 10", "uncertainties":[]}',
    '{"interpretation":"Book 10"}',
    'not JSON',
])
def test_interpreter_rejects_uncertainty_lost_values_and_invalid_output(payload):
    with pytest.raises(InterpretationError):
        normalize_prompt('Book १०', 'hi', provider_call=lambda *_: payload)


def test_provider_error_is_safe_and_english_cannot_use_translation_path():
    def fail(*_):
        raise RuntimeError('private provider details')
    with pytest.raises(InterpretationError, match='Interpretation failed') as exc:
        normalize_prompt('पुस्तक', 'hi', provider_call=fail)
    assert 'private provider details' not in str(exc.value)
    with pytest.raises(InterpretationError):
        normalize_prompt('Library', 'en', provider_call=fail)


def test_interpreter_preserves_negative_values():
    with pytest.raises(InterpretationError):
        normalize_prompt('Book −१०', 'hi', provider_call=lambda *_: '{"interpretation":"Book 10","uncertainties":[]}')
    assert normalize_prompt('Book −१०', 'hi', provider_call=lambda *_: '{"interpretation":"Book -10","uncertainties":[]}') == 'Book -10'


def test_fake_interpretation_keeps_names_restrictions_and_relationships():
    original = 'Book को Member से जोड़ें; केवल admin पढ़े, delete नहीं; सीमा ५।'
    expected = 'Book references Member; only admin may read, never delete; limit 5.'
    raw = json.dumps({'interpretation': expected, 'uncertainties': []})
    assert normalize_prompt(original, 'hi', provider_call=lambda *_: raw) == expected
