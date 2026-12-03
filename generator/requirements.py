"""Conservative traceability for a small, explicit subset of requests.

This is not a general natural-language parser. Excerpts are data and never
become code, paths, model names or authorization decisions.
"""
import hashlib
import re
from decimal import Decimal

from generator.engine import _term_matches_symbol, _to_plain_words
from generator.request_constraints import matching_entities, permission_clauses, permission_targets
from generator.request_text import schema_instructions

_IDENT = r'[A-Za-z][A-Za-z0-9_]*'
SECURITY_CATEGORIES = frozenset({'own_records', 'permission', 'approval', 'self_approval', 'self_approval_clarify', 'security_unrecognized', 'requirements_overflow'})
_PATTERNS = (
    ('partial_receipt', re.compile(r'\bpartial\s+(?:receipts?|receiving|deliver(?:y|ies))\b', re.I)),
    ('booking_overlap', re.compile(r'\b(?:prevent|reject|block|disallow)\s+(?:any\s+)?overlapping\s+'
                                  r'(?:bookings?|reservations?|appointments?|fittings?|rentals?)\b', re.I)),
    ('self_approval', re.compile(r'\b(?:cannot|can not|may not|must not|no|prevent|prohibit)\b[^.;]{0,80}\b(?:approve|approval)\b[^.;]{0,80}\b(?:own|self)\b|\b(?:cannot|can not|may not|must not)\s+approve\s+(?:their|his|her|your)\s+own\b[^.;]*', re.I)),
    ('self_approval_clarify', re.compile(r'\bwhether\s+(?:an?\s+|the\s+)?(?:approver|manager)\s+(?:can|may)\s+approve\s+(?:their\s+)?own\b[^.;]*', re.I)),
    ('required_field', re.compile(r'\b(?P<entity>' + _IDENT + r')\s+requires?\s+(?:(?:a|an|the)\s+)?(?P<field>' + _IDENT + r')\b(?:\s+(?:as|of type)\s+(?P<field_type>text|longtext|integer|decimal|boolean|date|datetime|choice|foreignkey)\b)?', re.I)),
    ('approval', re.compile(r'\bonly\s+(?P<role>' + _IDENT + r')\s+(?:can|may)\s+approve\s+(?P<state>' + _IDENT + r')\s+(?P<entity>' + _IDENT + r')\b', re.I)),
    ('own_records', re.compile(r'\b(?P<role>' + _IDENT + r')\s+(?:can|may)\s+(?:read|view)\s+only\s+their\s+own\s+(?P<entity>' + _IDENT + r')\b', re.I)),
    ('nonnegative', re.compile(r'\b(?:(?P<entity>' + _IDENT + r')\.)?(?P<field>' + _IDENT + r')\s+(?:cannot|can not|must not)\s+(?:become|be|go)\s+negative\b', re.I)),
    ('delete_ambiguous', re.compile(r'\bremove\s+(?:(?:a|an|the)\s+)?(?P<entity>' + _IDENT + r')\b(?!\s+(?:entity|field|from|to|on)\b)', re.I)),
    ('field_or_entity', re.compile(r'\badd\s+(?P<field>' + _IDENT + r')\s+to\s+(?:(?:each|every|the)\s+)?(?P<entity>' + _IDENT + r')\b', re.I)),
    ('relationship', re.compile(r'\b(?P<entity>' + _IDENT + r')\.(?P<field>' + _IDENT + r')\s+(?:references|refers to)\s+(?P<target>' + _IDENT + r')\b', re.I)),
    ('workflow_effect', re.compile(r'\b(?P<entity>' + _IDENT + r')\.(?P<transition>' + _IDENT + r')\s+adjusts\s+(?:(?P<relation>' + _IDENT + r')\.)?(?P<field>' + _IDENT + r')\s+by\s+(?P<amount>[+-]?\d+)(?:\s+with\s+minimum\s+(?P<minimum>[+-]?\d+(?:\.\d+)?))?\b', re.I)),
    ('date_order', re.compile(r'\b(?:(?P<entity>' + _IDENT + r')\.)?(?P<field>' + _IDENT + r'(?:\s+date)?)\s+must be\s+(?:on or )?after\s+(?:the\s+)?(?P<other>' + _IDENT + r'(?:\s+date)?)\b', re.I)),
)


def _matches(text, name):
    return _term_matches_symbol(_to_plain_words(text), _to_plain_words(name))


def _id(category, offset, excerpt):
    return 'R' + hashlib.sha256(f'{category}:{offset}:{excerpt}'.encode('utf-8')).hexdigest()[:12]


def extract_requirements(prompt):
    found = []
    for kind, pattern in _PATTERNS:
        for match in pattern.finditer(prompt):
            if kind == 'partial_receipt' and re.search(r'\b(?:no|without|exclude|excluding|prohibit|prohibits|disallow|disallows)\s+$', prompt[max(0, match.start()-30):match.start()], re.I):
                continue
            if kind == 'booking_overlap' and re.search(r"\b(?:not|don't|never|without|no need to)\s+$",
                                                       prompt[max(0, match.start()-30):match.start()], re.I):
                continue
            if kind == 'delete_ambiguous' and re.search(r'\b(?:can|may|cannot|not|to)\s+$', prompt[max(0, match.start()-20):match.start()], re.I):
                continue
            excerpt = match.group(0)[:200]
            found.append({'id': _id(kind, match.start(), excerpt), 'category': kind,
                          'excerpt': excerpt, 'reference': {k: v for k, v in match.groupdict().items() if v},
                          '_offset': match.start()})
    # Reuse the existing explicit schema parser on individual sentence spans.
    for sentence in re.finditer(r'[^.;]+', prompt):
        text = sentence.group(0).strip()
        for action, kind, name, target in schema_instructions(text):
            excerpt = text[:200]
            category = 'schema_' + kind
            found.append({'id': _id(category + action + name, sentence.start(), excerpt), 'category': category,
                          'excerpt': excerpt, 'reference': {'action': action, 'name': name, 'entity': target or ''},
                          '_offset': sentence.start()})
        for index, (role, actions, targets, denied, only) in enumerate(permission_clauses(text)):
            if re.search(r'\bonly\s+their\s+own\b', targets, re.I):
                continue  # The ownership-specific entry carries this clause.
            excerpt = text[:200]
            found.append({'id': _id('permission' + str(index), sentence.start(), excerpt), 'category': 'permission',
                          'excerpt': excerpt, 'reference': {'role': role, 'actions': ''.join(sorted(actions)),
                          'targets': targets, 'denied': denied, 'only': only}, '_offset': sentence.start()})
    # Keep unrecognized sentences visible instead of implying the recognized
    # patterns cover the entire request. Unknown security wording fails closed.
    start = 0
    for boundary in list(re.finditer(r'(?<=[.!?;])\s+|\n+', prompt)) + [None]:
        end = boundary.start() if boundary else len(prompt)
        sentence_text = prompt[start:end].strip()
        excerpt = sentence_text[:200]
        matching = [row for row in found if start <= row['_offset'] < end]
        privacy = bool(re.search(r'\b(?:private|privacy|confidential(?:ity)?|security|isolation|isolated|access control)\b', sentence_text, re.I))
        security = privacy or bool(re.search(r'\b(?:restrict(?:ed|ion|ions)?|access|permissions?|authentication|authorization|authorisation|passwords?)\b|\b(?:patients?|users?|employees?)\b[^.;]{0,60}\b(?:only|own)\b', sentence_text, re.I))
        if excerpt and (not matching or privacy or security and not any(row['category'] in SECURITY_CATEGORIES for row in matching)):
            category = 'security_unrecognized' if security else 'unverified'
            found.append({'id': _id(category, start, excerpt), 'category': category,
                          'excerpt': excerpt, 'reference': {}, '_offset': start})
        start = boundary.start() if boundary else end
    found.sort(key=lambda item: (item['_offset'], item['category']))
    for item in found:
        item.pop('_offset')
    # This explicit entry prevents interpreting an empty recognized set as coverage.
    overflow = len(found) > 30
    found = found[:30]
    if overflow:
        found.append({'id': 'requirements-overflow', 'category': 'requirements_overflow', 'excerpt': '', 'reference': {}})
    found.append({'id': 'unverified-remainder', 'category': 'unverified', 'excerpt': '', 'reference': {}})
    return found


def verify_requirements(prompt, spec, decisions=None):
    decisions = decisions if isinstance(decisions, dict) else {}
    rows = extract_requirements(prompt)
    entities = list(spec.entities) if spec is not None else []
    for row in rows:
        kind, ref = row['category'], row['reference']
        decision = decisions.get(row['id'])
        status, explanation = 'not_automatically_verified', 'Other request details may not be recognized or checked.'
        if decision == 'superseded' and kind != 'unverified' and kind not in SECURITY_CATEGORIES:
            status, explanation = 'superseded', 'You explicitly removed this requirement from the approved design.'
        elif kind == 'requirements_overflow':
            status, explanation = 'unsupported', 'The request exceeds the review limit. Split it into smaller requests so no security requirement is omitted.'
        elif kind == 'security_unrecognized':
            status, explanation = 'unsupported', 'This access or privacy requirement cannot be checked reliably. Restate it using a supported access policy; it cannot be waived here.'
        elif kind == 'partial_receipt':
            status, explanation = 'unsupported', 'Partial receipts or deliveries cannot be represented by the supported stock workflow; receipts and sales process the entire declared collection.'
        elif kind == 'booking_overlap':
            status, explanation = 'unsupported', 'The generated app can store booking dates, but cannot prevent date conflicts across separate records.'
        elif kind == 'self_approval':
            status, explanation = 'unsupported', 'A restriction based on whether the approver is the requester is not supported.'
        elif kind == 'self_approval_clarify':
            if decision == 'self_allowed':
                status, explanation = 'not_automatically_verified', 'No self-approval restriction will be added; ordinary access checks still apply.'
            elif decision == 'self_forbidden':
                status, explanation = 'unsupported', 'Excluding self-approval cannot be represented by the current workflow system.'
            else:
                status, explanation = 'ambiguous', 'May the approver approve their own request? Excluding self-approval is not supported.'
        elif kind == 'delete_ambiguous':
            if decision == 'delete_records':
                status, explanation = 'not_automatically_verified', 'Record deletion depends on the role permissions you approve below.'
            elif decision == 'remove_entity':
                absent = not any(_matches(ref['entity'], e.name) for e in entities)
                status = 'verified' if absent else 'missing'
                explanation = 'The entity is absent.' if absent else 'The requested entity is still present.'
            else:
                status, explanation = 'ambiguous', 'Does remove mean deleting records or removing the entity from the design?'
        elif kind == 'own_records':
            if decision != 'creator':
                status, explanation = 'ambiguous', 'Does own mean records created by the signed-in user? Assigned-employee access is not supported.'
            else:
                targets = [e for e in entities if _matches(ref['entity'], e.name)]
                roles = [r for r in spec.roles if _matches(ref['role'], r)] if spec else []
                valid = len(targets) == 1 and len(roles) == 1 and targets[0].ownership is not None and roles[0] not in targets[0].ownership.privileged_roles and 'r' in targets[0].permissions.get(roles[0], '')
                status, explanation = ('verified', 'The role can read its own creator-owned records; superusers bypass ownership.') if valid else ('missing', 'The requested role and creator-ownership policy do not match the saved entity.')
        elif kind == 'field_or_entity':
            if decision not in {'field', 'related_entity'}:
                status, explanation = 'ambiguous', 'Should this be a field or a relationship to another entity?'
            else:
                targets = [e for e in entities if _matches(ref['entity'], e.name)]
                fields = [f for e in targets for f in e.fields if _matches(ref['field'], f.name)]
                valid = len(targets) == 1 and len(fields) == 1 and (
                    fields[0].type != 'foreignkey' if decision == 'field' else
                    fields[0].type == 'foreignkey' and _matches(ref['field'], fields[0].to))
                status, explanation = ('verified', 'The selected interpretation matches the saved field.') if valid else ('missing', 'The saved field does not match your selected interpretation.')
        elif kind == 'required_field':
            targets = matching_entities(ref['entity'], entities)
            valid = len(targets) == 1 and any(_matches(ref['field'], f.name) and f.required and
                    (not ref.get('field_type') or f.type == ref['field_type'].lower()) for f in targets[0].fields)
            status, explanation = ('verified', 'The named entity has the required field.') if valid else ('missing', 'The named entity or required field is missing.')
        elif kind == 'relationship':
            targets = [e for e in entities if _matches(ref['entity'], e.name)]
            valid = len(targets) == 1 and any(_matches(ref['field'], f.name) and f.type == 'foreignkey' and
                                               _matches(ref['target'], f.to) for f in targets[0].fields)
            status, explanation = ('verified', 'The named foreign key references the requested entity.') if valid else ('missing', 'The foreign key or requested target is missing.')
        elif kind == 'workflow_effect':
            targets = [e for e in entities if _matches(ref['entity'], e.name)]
            transitions = [t for e in targets if e.workflow for t in e.workflow.transitions
                           if _matches(ref['transition'], t.name)]
            valid = len(targets) == 1 and len(transitions) == 1 and any(
                effect.kind == 'adjust' and _matches(ref['field'], effect.field) and
                effect.amount == int(ref['amount']) and
                ((not ref.get('relation') and effect.target == 'self') or
                 (ref.get('relation') and effect.target == 'related' and effect.relation and _matches(ref['relation'], effect.relation))) and
                (not ref.get('minimum') or Decimal(str(effect.minimum)) == Decimal(ref['minimum']))
                for effect in transitions[0].effects)
            status, explanation = ('verified', 'The named transition has the specified adjustment effect.') if valid else ('missing', 'The named transition and adjustment effect do not match.')
        elif kind == 'date_order':
            candidates = [e for e in entities if (not ref.get('entity') or _matches(ref['entity'], e.name))
                          and any(_matches(ref['field'], f.name) for f in e.fields)
                          and any(_matches(ref['other'], f.name) for f in e.fields)]
            if isinstance(decision, str) and decision.startswith('entity:'):
                candidates = [e for e in candidates if e.name == decision[7:]]
            if len(candidates) != 1:
                status, explanation = 'ambiguous', 'Identify the entity containing both fields.'
            else:
                entity = candidates[0]
                valid = all(next(f for f in entity.fields if _matches(name, f.name)).type in {'date', 'datetime'} for name in (ref['field'], ref['other'])) and any(rule.kind == 'compare' and _matches(ref['field'], rule.field) and
                            _matches(ref['other'], rule.other_field) and
                            rule.operator == ('gte' if 'on or' in row['excerpt'].lower() else 'gt')
                            for rule in entity.rules)
                status, explanation = ('verified', 'The named fields have the requested ordering rule.') if valid else ('missing', 'The named fields lack the requested ordering rule.')
        elif kind == 'permission':
            role_names = [role for role in spec.roles if _matches(ref['role'], role)] if spec else []
            if ref['role'].lower() in {'i', 'we', 'you', 'people', 'users', 'staff'} and not role_names:
                status, explanation = 'not_automatically_verified', 'The generic subject does not identify a declared role.'
            else:
                targets, complete = permission_targets(ref['targets'], entities)
                actions = set(ref['actions'])
                valid = len(role_names) == 1 and bool(targets) and complete
                if valid:
                    role = role_names[0]
                    valid = all(not (set(e.permissions.get(role, '')) & actions) if ref['denied'] else actions <= set(e.permissions.get(role, '')) for e in targets)
                    if valid and ref['only'] and not ref['denied']:
                        valid = all(not (set(e.permissions.get(role, '')) - actions) and (e in targets or not e.permissions.get(role, '')) for e in entities)
                status, explanation = ('verified', 'The named role permissions match this request.') if valid else ('missing', 'The named role, target, or permissions do not match.')
        elif kind == 'approval':
            targets = [e for e in entities if _matches(ref['entity'], e.name)]
            roles = [r for r in spec.roles if _matches(ref['role'], r)] if spec else []
            transitions = [t for e in targets if e.workflow for t in e.workflow.transitions
                           if any(_matches(ref['state'], state) for state in t.from_states) and _matches('approved', t.to_state)]
            valid = len(targets) == 1 and len(roles) == 1 and transitions and all(set(t.roles) == {roles[0]} for t in transitions) and 'u' in targets[0].permissions.get(roles[0], '')
            if not valid:
                status, explanation = 'missing', 'The named approval transition, role, or update permission does not match.'
            elif decision != 'allow_superusers':
                status, explanation = 'ambiguous', 'Superusers bypass role restrictions. Is that exception acceptable?'
            else:
                status, explanation = 'verified', 'Only the named role can approve among ordinary users; superusers bypass role restrictions.'
        elif kind == 'nonnegative':
            targets = [e for e in entities if not ref.get('entity') or _matches(ref['entity'], e.name)]
            if isinstance(decision, str) and decision.startswith('entity:'):
                targets = [e for e in targets if e.name == decision[7:]]
            candidates = [(e, f) for e in targets for f in e.fields if _matches(ref['field'], f.name)]
            if not candidates and ref.get('entity'):
                status, explanation = 'missing', 'The named entity or field is missing.'
            elif len(candidates) != 1:
                status, explanation = 'ambiguous', 'Identify which entity contains this field.'
            else:
                entity, field = candidates[0]
                valid = any(r.kind == 'range' and r.field == field.name and r.min is not None and r.min >= 0 for r in entity.rules)
                status, explanation = ('verified', 'The field has a nonnegative database-backed range rule.') if valid else ('missing', 'The named field has no nonnegative range rule.')
                row['reference']['entity'] = entity.name
        elif kind in {'schema_entity', 'schema_field'}:
            targets = [e for e in entities if _matches(ref['entity'] or ref['name'], e.name)]
            expected = ref['action'] == 'add'
            valid = bool(targets) == expected if kind == 'schema_entity' else bool(targets) and all(any(_matches(ref['name'], f.name) for f in e.fields) == expected for e in targets)
            status, explanation = ('verified', 'The explicit schema instruction matches the saved design.') if valid else ('missing', 'The explicit schema instruction does not match the saved design.')
        # These checks inspect specification data; they do not execute the
        # generated app or establish that a particular revision was tested.
        if status == 'verified':
            status = 'represented'
        labels = {'represented': 'Represented in the spec — needs review', 'missing': 'Missing',
                  'ambiguous': 'Clarification needed', 'unsupported': 'Unsupported',
                  'not_automatically_verified': 'Not automatically verified', 'superseded': 'Explicitly superseded'}
        evidence = ('Saved specification: ' + explanation + ' No runtime check has been recorded for this revision.'
                    if status == 'represented' else 'No executed runtime check is recorded for this revision.')
        row.update(status=status, status_label=labels[status], explanation=explanation,
                   evidence=evidence, security_sensitive=kind in SECURITY_CATEGORIES,
                   can_decide=kind != 'unverified' and (kind not in SECURITY_CATEGORIES or
                              kind in {'own_records', 'approval', 'self_approval_clarify'}))
    return rows
