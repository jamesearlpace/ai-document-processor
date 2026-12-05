"""Pure JSON review rules. Unreadable values require a person."""
import json
from decimal import InvalidOperation
from pipelineUtils.field_diff import number

MISSING = object()
OPERATORS = {'>', '>=', '<', '<=', '==', '!=', 'missing', 'in', 'not_in', 'contains'}


def field_value(value, path):
    for part in path.split('.'):
        if not isinstance(value, dict) or part not in value:
            return MISSING
        value = value[part]
    return value


def matches(value, op, expected=None):
    if op == 'missing':
        return value is MISSING or value is None or value == ''
    if value is MISSING or value is None:
        raise ValueError('A required field is missing')
    if op in ('>', '>=', '<', '<='):
        left, right = number(value), number(expected)
        return {'>': left > right, '>=': left >= right, '<': left < right, '<=': left <= right}[op]
    if op == '==':
        return value == expected
    if op == '!=':
        return value != expected
    if op in ('in', 'not_in'):
        if not isinstance(expected, list):
            raise ValueError('Membership rules require a list')
        return (value in expected) if op == 'in' else (value not in expected)
    if op == 'contains':
        if not isinstance(value, (str, list)):
            raise ValueError('Contains requires text or a list')
        return expected in value
    raise ValueError('Unknown rule operator')


def evaluate(output, rules):
    try:
        value = json.loads(output) if isinstance(output, str) else output
        json.dumps(value, allow_nan=False)
        if not isinstance(value, (dict, list)):
            raise ValueError('An object or list is required')
        if isinstance(value, list) and not all(isinstance(item, dict) for item in value):
            raise ValueError('List items must be objects')
    except (ValueError, TypeError):
        return {'output': output, 'needs_review': True, 'reasons': [{'reason': 'invalid_json'}]}
    if not isinstance(rules, dict) or not isinstance(rules.get('when_any', []), list):
        return {'output': value, 'needs_review': True, 'reasons': [{'reason': 'invalid_rules'}]}
    mode = rules.get('mode', 'rules')
    if mode == 'always':
        return {'output': value, 'needs_review': True, 'reasons': [{'reason': rules.get('configuration_error', 'always')}]}
    if mode == 'never':
        return {'output': value, 'needs_review': False, 'reasons': []}
    if mode != 'rules':
        return {'output': value, 'needs_review': True, 'reasons': [{'reason': 'invalid_review_mode'}]}
    reasons = []
    items = value if isinstance(value, list) else [value]
    if not items:
        reasons.append({'reason': 'empty_output'})
    for index, rule in enumerate(rules.get('when_any', [])):
        try:
            if not isinstance(rule, dict) or not isinstance(rule.get('field'), str) or rule.get('op') not in OPERATORS:
                raise ValueError('Invalid rule')
            for item in items:
                observed = field_value(item, rule['field'])
                if matches(observed, rule['op'], rule.get('value')):
                    reason = {'reason': 'rule', 'rule': index, 'field': rule['field'], 'op': rule['op'],
                              'value': None if observed is MISSING else observed}
                    if rule.get('approver_role'):
                        reason['approver_role'] = rule['approver_role']
                    reasons.append(reason)
                    break
        except (ValueError, TypeError, InvalidOperation, OverflowError):
            reasons.append({'reason': 'unreadable_rule_value', 'rule': index,
                            'field': rule.get('field') if isinstance(rule, dict) else None})
    return {'output': value, 'needs_review': bool(reasons), 'reasons': reasons}
