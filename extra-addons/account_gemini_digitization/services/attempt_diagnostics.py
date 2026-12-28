"""Bounded, allowlisted attempt evidence; no raw requests/responses or PDF data."""
import json
import math
import re

from .diagnostics import sanitize_diagnostics


MAX_ROWS = 100
MAX_CANDIDATES = 50


def _number(value):
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def _text(value):
    value = str(value or '')
    value = re.sub(r'(?i)(?:https?://|data:)[^\s]+', '[REDACTED]', value)
    value = re.sub(r'(?i)\bBearer\s+\S+|\b(?:api[_ -]?key|password|token)\s*[:=]\s*\S+', '[REDACTED]', value)
    value = re.sub(r'\b[^\s@]+@[^\s@]+\.[^\s@]+|\bUA\d{27}\b', '[REDACTED]', value)
    value = re.sub(r'[A-Za-z0-9+/=]{100,}', '[REDACTED]', value)
    return re.sub(r'[\x00-\x1f]', ' ', value)[:256]


def _state(record):
    return record.env.context.get('gemini_diagnostic')


def _row(line):
    state = _state(line)
    if state is None:
        return None
    rows = state.get('rows')
    if rows is None:
        rows = {}
        state['rows'] = rows
    if line.id not in rows and len(rows) >= MAX_ROWS:
        return None
    if line.id not in rows:
        rows[line.id] = {
            'sequence': line.sequence,
            'recognized_name': _text(line.supplier_product_name or line.description),
            'quantity': _number(line.quantity), 'price_unit': _number(line.price_unit),
            'price_without_tax': _number(line.price_unit_without_tax),
            'price_with_tax': _number(line.price_unit_with_tax),
            'tax_rate': _number(line.tax_rate), 'price_tax_mode': line.price_tax_mode,
            'subtotal': _number(line.line_subtotal_without_tax),
            'tax_amount': _number(line.line_tax_amount), 'total': _number(line.line_total_with_tax),
            'validation': {
                'quantity': 'pass' if line.quantity > 0 else 'fail',
                'price': 'pass' if line.price_unit > 0 else 'fail',
                'tax': 'not_checked',
            },
            'apply': {'stage': 'not_reached', 'result': 'not_checked'},
            'match_status': line.match_status,
        }
    return rows[line.id]


def capture_rows(job):
    state = _state(job)
    if state is None:
        return
    state['normalized_line_count'] = len(job.line_ids)
    for line in job.line_ids[:MAX_ROWS]:
        _row(line)


def capture_search(line, products):
    row = _row(line)
    if row is not None:
        row['discovered_product_count'] = len(products)


def capture_match(line, candidates, reason=False):
    row = _row(line)
    if row is None:
        return
    ranked = sorted(candidates, key=lambda c: c.get('score', 0), reverse=True)
    row.update({
        'match_status': line.match_status,
        'selected_product_id': line.matched_product_id.id or None,
        'match_score': _number(line.match_score), 'match_method': _text(line.match_method),
        'assignment_reason': _text(reason),
        'candidate_count': len(candidates), 'candidates_truncated': len(candidates) > MAX_CANDIDATES,
        'candidate_ids': [c['product'].id for c in ranked[:1000] if c.get('product')],
        'candidate_ids_truncated': len(candidates) > 1000,
        'candidates': [{
            'id': c['product'].id, 'code': _text(c['product'].default_code),
            'score': _number(c.get('score')), 'method': _text(c.get('method')),
            'base_score': _number(c.get('base_score')),
            'similarity_score': _number(c.get('similarity_score')),
            'penalties': [_text(p) for p in c.get('penalties', [])[:5]],
            'supplier_signal': _text(c.get('supplierinfo_signal')),
        } for c in ranked[:MAX_CANDIDATES] if c.get('product')],
    })


def capture_apply(line, stage, result, reason=False, tax_ids=None):
    row = _row(line)
    if row is None:
        return
    row['apply'] = {'stage': stage, 'result': result, 'reason': _text(reason)}
    if stage == 'tax_selection' and result == 'rejected':
        row['validation']['tax'] = 'fail'
    if stage == 'ready':
        row['validation']['tax'] = 'pass'
        row['validation']['tax_ids'] = tax_ids or []


def render_report(state, outcome, document_id, attachment_id, secrets=()):
    # Do not serialize the context state wholesale: it may acquire sensitive
    # transport metadata in the future. Every persisted key is explicit.
    report = {
        'schema': 1, 'attempted_at_utc': str(state.get('attempted_at') or ''),
        'outcome': outcome, 'last_stage': state.get('stage'),
        'document_id': document_id, 'attachment_id': attachment_id,
        'gemini_line_count': state.get('gemini_line_count'),
        'normalized_line_count': state.get('normalized_line_count'),
        'rows_truncated': (state.get('normalized_line_count') or 0) > MAX_ROWS,
        'http_status': _number(state.get('http_status')),
        'rows': list((state.get('rows') or {}).values())[:MAX_ROWS],
    }
    rendered = json.dumps(sanitize_diagnostics(report, secrets), ensure_ascii=False, indent=2)
    for secret in secrets:
        if secret:
            rendered = re.sub(re.escape(str(secret)), '[REDACTED]', rendered, flags=re.I)
    return rendered
