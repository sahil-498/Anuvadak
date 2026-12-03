"""Review state for explicit original-prompt requirements."""
from generator.requirements import verify_requirements
from web.spec_review import validate_reviewed_spec
from generator.access_requirements import (
    AccessRequirementError, SENSITIVE_ACCESS, missing_sensitive_scopes, requirements_for_request,
)


class RequirementResolutionError(ValueError):
    pass


def draft_access_requirements(draft):
    stored = draft.access_requirements
    if stored is None:
        raise AccessRequirementError('This draft predates access provenance. Prepare the request again before building.')
    if not isinstance(stored, list) or any(not isinstance(item, str) for item in stored):
        return stored
    return list(dict.fromkeys(stored + requirements_for_request(draft.original_prompt) +
                              requirements_for_request(draft.interpreted_prompt)))


def draft_requirements(draft):
    access = draft_access_requirements(draft)
    spec = validate_reviewed_spec(draft.spec, access)
    rows = verify_requirements(draft.interpreted_prompt if draft.prompt_locale != 'en' else draft.original_prompt, spec, draft.requirement_decisions)
    if SENSITIVE_ACCESS in access:
        missing = missing_sensitive_scopes(spec, access)
        rows.append({
            'id': 'sensitive-record-scope', 'category': 'access_policy', 'excerpt': '',
            'status': 'missing' if missing else 'represented',
            'status_label': 'Missing row access rules' if missing else 'Row access rules present',
            'reference': {'entities': ', '.join(missing)} if missing else {},
            'explanation': ('Add creator ownership or account-linked scope to the listed entities. '
                            'Account-linked scope must cover every ordinary role with a grant. With creator ownership, '
                            'leave at least one role subject to that scope.' if missing else
                            'Review who receives each role and which roles are allowed to see other accounts’ records.'),
            'evidence': 'The server checks this policy against the saved specification before every build.',
            'security_sensitive': True, 'can_decide': False,
        })
    for entity in spec.entities:
        if entity.system_managed:
            continue
        for role, grants in entity.permissions.items():
            if 'r' not in grants and ('u' in grants or 'd' in grants):
                rows.append({
                    'id': f'interactive-access-{entity.name}-{role}', 'category': 'access_policy', 'excerpt': '',
                    'status': 'not_automatically_verified', 'status_label': 'Edit or delete requires read access',
                    'reference': {'entity': entity.name, 'role': role},
                    'explanation': 'The edit and delete screens require read access. Review this role and change its permissions if interactive access is intended.',
                    'evidence': 'Interactive permissions are enforced by the generated views and admin.',
                    'security_sensitive': True, 'can_decide': False,
                })
    from web.requirement_evidence import CHECK_ID, SCOPE, input_hash, spec_hash
    from web.models import RequirementEvidence
    current_input, current_spec = input_hash(draft, spec), spec_hash(spec)
    evidence = {item.requirement_id: item for item in RequirementEvidence.objects.filter(
        draft=draft, revision=draft.revision, input_hash=current_input, spec_hash=current_spec,
        check_id=CHECK_ID, scope=SCOPE).order_by('created_at', 'pk')}
    previous = {item.requirement_id: item for item in RequirementEvidence.objects.filter(
        draft=draft, check_id=CHECK_ID, scope=SCOPE).order_by('created_at', 'pk')}
    for row in rows:
        row['revision'] = draft.revision
        item = evidence.get(row['id'])
        if item and row['category'] == 'required_field' and row['status'] == 'represented':
            row['evidence'] = (f'{item.scope} Result: {item.outcome}; revision {item.revision}; '
                               f'spec SHA-256 {item.spec_hash}; check {item.check_id}.')
            if item.outcome == 'passed':
                row['status'] = 'verified'
                row['status_label'] = 'Verified by an executed check'
        elif not item and row['id'] in previous:
            old = previous[row['id']]
            row['evidence'] = (f'Earlier check {old.check_id}: {old.outcome}; revision {old.revision}; '
                               f'spec SHA-256 {old.spec_hash}. This evidence does not apply to the current revision or inputs. '
                               f'Scope: {old.scope}')
    return rows


def decision_allowed(row, value, spec):
    if row['category'] == 'unverified':
        return False
    if value == 'superseded':
        return not row.get('security_sensitive', False)
    choices = {'own_records': {'creator'}, 'delete_ambiguous': {'delete_records', 'remove_entity'},
               'field_or_entity': {'field', 'related_entity'}, 'approval': {'allow_superusers'},
               'self_approval_clarify': {'self_allowed', 'self_forbidden'}}
    if value in choices.get(row['category'], set()):
        return True
    return (row['category'] in {'nonnegative', 'date_order'} and value.startswith('entity:')
            and value[7:] in {entity['name'] for entity in spec['entities']})


def blocks_build(rows):
    return any(row['status'] in {'ambiguous', 'missing', 'unsupported'} for row in rows)


def requirement_groups(rows):
    """Present the current revision's results in review order."""
    sections = (
        ('ambiguous', 'Needs clarification', 'Choose the meaning you intended.'),
        ('missing', 'Missing', 'Edit the design or explicitly revise the requirement.'),
        ('unsupported', 'Unsupported', 'Revise the request to use a supported feature.'),
        ('not_automatically_verified', 'Not automatically verified', 'Compare the full request with the saved design.'),
        ('represented', 'Represented in the spec', 'Review the design and check behavior in the generated app.'),
        ('verified', 'Verified by an executed check', 'Read the evidence for the scope of the check.'),
        ('superseded', 'Removed from the approved design', 'These requirements were explicitly removed.'),
    )
    return [
        {'status': status, 'label': label, 'next_step': next_step,
         'rows': matching}
        for status, label, next_step in sections
        if (matching := [row for row in rows if row['status'] == status])
    ]
