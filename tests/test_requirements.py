import pytest

from generator.requirements import verify_requirements
from generator.request_constraints import validate_request_constraints
from generator.spec_schema import AppSpec


def spec():
    return AppSpec.model_validate({'app_name': 'Example', 'theme': 'forest', 'roles': ['employee', 'manager'],
        'entities': [{'name': 'Order', 'fields': [
            {'name': 'shelf_code', 'type': 'text', 'required': True},
            {'name': 'quantity', 'type': 'integer'},
            {'name': 'status', 'type': 'choice', 'required': True, 'options': ['submitted', 'approved']}],
            'permissions': {'employee': 'r', 'manager': 'ru'},
            'ownership': {'privileged_roles': ['manager']},
            'rules': [{'kind': 'range', 'field': 'quantity', 'min': 0, 'message': 'Nonnegative'}],
            'workflow': {'field': 'status', 'initial': 'submitted', 'transitions': [
                {'name': 'approve', 'from_states': ['submitted'], 'to_state': 'approved', 'roles': ['manager']}]}}]})


def test_precise_requirements_and_original_excerpts():
    prompt = 'Order requires shelf_code. Only managers may approve submitted orders. Order.quantity cannot become negative.'
    rows = verify_requirements(prompt, spec())
    assert [item['status'] for item in rows] == ['represented', 'ambiguous', 'represented', 'not_automatically_verified']
    accepted = verify_requirements(prompt, spec(), {rows[1]['id']: 'allow_superusers'})
    assert accepted[1]['status'] == 'represented' and 'superusers' in accepted[1]['explanation']
    assert all(item['excerpt'] in prompt for item in rows if item['excerpt'])
    assert verify_requirements(prompt, spec()) == rows
    validate_request_constraints(prompt, spec())


def test_unrelated_changes_do_not_meet_requirements():
    changed = spec().model_dump(mode='json')
    changed['entities'][0]['fields'][0]['required'] = False
    changed['entities'][0]['workflow']['transitions'][0]['roles'] = ['employee']
    changed['entities'][0]['permissions']['employee'] = 'ru'
    changed['entities'][0]['rules'][0]['field'] = 'quantity'
    changed['entities'][0]['rules'][0]['min'] = -1
    invalid = AppSpec.model_validate(changed)
    prompt = 'Order requires shelf_code. Only managers may approve submitted orders. Order.quantity cannot become negative.'
    assert [r['status'] for r in verify_requirements(prompt, invalid)][:3] == ['missing'] * 3
    with pytest.raises(ValueError):
        validate_request_constraints(prompt, invalid)


def test_ownership_requires_explicit_creator_interpretation():
    prompt = 'Employees may read only their own orders.'
    row = verify_requirements(prompt, spec())[0]
    assert row['status'] == 'ambiguous'
    resolved = verify_requirements(prompt, spec(), {row['id']: 'creator'})[0]
    assert resolved['status'] == 'represented'
    assert verify_requirements(prompt, spec(), {row['id']: 'superseded'})[0]['status'] == 'ambiguous'


def test_self_approval_restriction_is_not_representable():
    assert verify_requirements('Managers cannot approve their own orders.', spec())[0]['status'] == 'unsupported'
    prompt = 'Clarify whether an approver may approve their own request.'
    item = verify_requirements(prompt, spec())[0]
    assert item['status'] == 'ambiguous'
    assert verify_requirements(prompt, spec(), {item['id']: 'self_forbidden'})[0]['status'] == 'unsupported'
    assert verify_requirements(prompt, spec(), {item['id']: 'self_allowed'})[0]['status'] == 'not_automatically_verified'


def test_negated_overlap_requirement_does_not_block_review():
    rows = verify_requirements("Do not block overlapping bookings.", spec())
    assert all(row["status"] != "unsupported" for row in rows)


def test_exact_entity_name_is_preferred_for_required_fields_and_permissions():
    data = spec().model_dump(mode="json")
    data["entities"].append({
        "name": "OrderLog", "fields": [{"name": "note", "type": "text"}],
        "permissions": {"manager": "r"},
    })
    actual = AppSpec.model_validate(data)
    prompt = "Order requires shelf_code. Employee can read Order. Employee cannot read OrderLog."
    assert [row["status"] for row in verify_requirements(prompt, actual)][:3] == ["represented"] * 3
    validate_request_constraints(prompt, actual)
    with pytest.raises(ValueError):
        validate_request_constraints("Employee can read OrderLog.", actual)


def test_relationship_clarification_does_not_accept_wrong_target():
    data = spec().model_dump(mode='json')
    data['entities'].append({'name': 'Customer', 'fields': [{'name': 'name', 'type': 'text'}], 'permissions': {}})
    data['entities'][0]['fields'].append({'name': 'customer', 'type': 'foreignkey', 'to': 'Customer'})
    actual = AppSpec.model_validate(data)
    prompt = 'Add customer to Order.'
    row = verify_requirements(prompt, actual)[0]
    assert row['status'] == 'ambiguous'
    assert verify_requirements(prompt, actual, {row['id']: 'field'})[0]['status'] == 'missing'
    assert verify_requirements(prompt, actual, {row['id']: 'related_entity'})[0]['status'] == 'represented'


def test_field_type_permission_relationship_and_date_order_are_specific():
    data = spec().model_dump(mode='json')
    data['entities'].append({'name': 'Customer', 'fields': [{'name': 'name', 'type': 'text'}],
                             'permissions': {'manager': 'r'}})
    order = data['entities'][0]
    order['fields'] += [{'name': 'customer', 'type': 'foreignkey', 'to': 'Customer'},
                        {'name': 'start_date', 'type': 'date'}, {'name': 'end_date', 'type': 'date'}]
    order['rules'].append({'kind': 'compare', 'field': 'end_date', 'operator': 'gte',
                           'other_field': 'start_date', 'message': 'Dates'})
    checked = AppSpec.model_validate(data)
    prompt = 'Order requires shelf_code as text. Order.customer references Customer. Order.end_date must be on or after start_date. Employees cannot delete orders.'
    rows = verify_requirements(prompt, checked)
    assert [r['status'] for r in rows] == ['represented', 'represented', 'represented', 'represented', 'not_automatically_verified']
    data['entities'][0]['fields'][-3]['to'] = 'Order'
    data['entities'][0]['rules'][-1]['operator'] = 'gt'
    data['entities'][0]['permissions']['employee'] = 'rd'
    bad = AppSpec.model_validate(data)
    assert [r['status'] for r in verify_requirements(prompt, bad)][1:4] == ['missing', 'missing', 'missing']
    with pytest.raises(ValueError):
        validate_request_constraints(prompt, bad)


def test_effect_requires_the_named_transition_relation_and_amount():
    data = spec().model_dump(mode='json')
    data['entities'].append({'name': 'Product', 'fields': [{'name': 'stock', 'type': 'integer', 'required': True}], 'permissions': {}})
    order = data['entities'][0]
    order['fields'].append({'name': 'product', 'type': 'foreignkey', 'to': 'Product'})
    order['workflow']['transitions'][0]['effects'] = [
        {'kind': 'adjust', 'target': 'related', 'relation': 'product', 'field': 'stock', 'amount': -1, 'minimum': 0}]
    prompt = 'Order.approve adjusts product.stock by -1 with minimum 0.'
    actual = AppSpec.model_validate(data)
    assert verify_requirements(prompt, actual)[0]['status'] == 'represented'
    data['entities'][0]['workflow']['transitions'][0]['effects'][0]['amount'] = -2
    bad = AppSpec.model_validate(data)
    assert verify_requirements(prompt, bad)[0]['status'] == 'missing'
    with pytest.raises(ValueError):
        validate_request_constraints(prompt, bad)


def test_partial_receipt_detection_does_not_confuse_payments_or_exclusions():
    from generator.requirements import extract_requirements
    categories = lambda prompt: [row['category'] for row in extract_requirements(prompt)]
    assert 'partial_receipt' in categories('Support partial receipts and partial payments.')
    assert 'partial_receipt' not in categories('Allow partial payments and no partial receipts.')


def test_spec_match_is_not_claimed_as_executed_verification():
    row = verify_requirements('Order requires shelf_code.', spec())[0]
    assert row['status'] == 'represented'
    assert 'needs review' in row['status_label'].lower()
    assert 'No runtime check' in row['evidence']


@pytest.mark.parametrize('prompt', [
    'Employees may read only their own orders.',
    'Employees cannot delete orders.',
    'Managers cannot approve their own orders.',
])
def test_security_requirement_cannot_be_superseded(prompt):
    from web.requirements import decision_allowed
    row = verify_requirements(prompt, spec())[0]
    assert row['security_sensitive']
    assert not decision_allowed(row, 'superseded', spec().model_dump(mode='json'))
    assert verify_requirements(prompt, spec(), {row['id']: 'superseded'})[0]['status'] != 'superseded'


def test_unrecognized_sentences_are_visible_and_security_fails_closed():
    rows = verify_requirements('Order requires shelf_code. Send a reminder later. Keep records private.', spec())
    reminder = next(row for row in rows if row['excerpt'] == 'Send a reminder later.')
    privacy = next(row for row in rows if row['category'] == 'security_unrecognized')
    assert reminder['status'] == 'not_automatically_verified'
    assert privacy['status'] == 'unsupported' and privacy['security_sensitive']
    revised = verify_requirements('Order requires shelf_code. Send a reminder later. Keep records private.', spec(), {privacy['id']: 'superseded'})
    assert next(row for row in revised if row['id'] == privacy['id'])['status'] == 'unsupported'
    assert any(row['category'] == 'security_unrecognized' and row['status'] == 'unsupported'
               for row in verify_requirements('Remove employee access.', spec()))


def test_overflow_and_combined_privacy_language_fail_closed():
    prompt = ' '.join(f'Order requires field{i}.' for i in range(31)) + ' Keep records private.'
    rows = verify_requirements(prompt, spec(), {'requirements-overflow': 'superseded'})
    overflow = next(row for row in rows if row['category'] == 'requirements_overflow')
    assert overflow['status'] == 'unsupported' and overflow['security_sensitive']
    rows = verify_requirements('Employees cannot delete orders and keep records private.', spec())
    assert any(row['category'] == 'security_unrecognized' and row['status'] == 'unsupported' for row in rows)
    rows = verify_requirements('Order requires shelf_code ' + ('and details ' * 25) + 'and keep patient records private.', spec())
    assert any(row['category'] == 'security_unrecognized' and row['status'] == 'unsupported' for row in rows)
