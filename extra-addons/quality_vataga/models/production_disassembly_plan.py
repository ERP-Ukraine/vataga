"""Validate explicit D allocations; never infer physical composition or move stock.

Finished quantities are whole pieces in the immutable bad-scope snapshot.
Component quantities are in each source product's native UoM. Callers must
prove native lines, authority and live stock under a common lock before posting.
"""
from collections import defaultdict
from math import isclose, isfinite


def _id(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError('invalid_id')
    return value


def _amount(value, *, pieces=False):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not isfinite(value) or value <= 0 or (pieces and value != int(value))):
        raise ValueError('invalid_quantity')
    return value


def _ids(values):
    if not isinstance(values, (list, tuple)):
        raise ValueError('invalid_id_list')
    result = {_id(value) for value in values}
    if len(result) != len(values):
        raise ValueError('duplicate_physical_id')
    return result


def plan_actual_component_recovery(sources, requested, selected_unit_ids, *, finished_quantity=None):
    """Validate actual returns of selected outputs, without allocating other outputs.

    Source limits and expected physical parents are supplied from posted native
    consumption. Posting must additionally lock/check real previous Stock returns.
    """
    selected = _ids(selected_unit_ids)
    if not selected and finished_quantity is None:
        raise ValueError('missing_finished_identity')
    if finished_quantity is not None:
        _amount(finished_quantity, pieces=True)
        if selected:
            raise ValueError('mixed_identity_and_quantity_scope')
    raw = {_id(row['id']): row for row in sources}
    if len(raw) != len(sources):
        raise ValueError('duplicate_source')
    rows, seen, units = [], set(), set()
    for row in requested:
        key = _id(row['raw_line_id'])
        if key not in raw or key in seen:
            raise ValueError('foreign_or_duplicate_return')
        seen.add(key)
        amount = row['quantity']
        if isinstance(amount, bool) or not isinstance(amount, (float, int)) or not isfinite(amount) or amount < 0:
            raise ValueError('invalid_quantity')
        if not amount:
            continue
        source = raw[key]
        rounding = _amount(source['rounding'])
        if (amount > _amount(source['quantity']) + 1e-9
                or not isclose(amount / rounding, round(amount / rounding), abs_tol=1e-9)):
            raise ValueError('excess_or_unrepresentable_return')
        current = _ids(row.get('unit_ids', []))
        expected = _ids(source.get('expected_unit_ids', []))
        if (current != expected or current & units
                or source.get('identified') and not isclose(
                    amount, len(current) * _amount(source['unit_quantity']), abs_tol=1e-9)
                or source.get('tracking') == 'serial' and not isclose(amount, source['unit_quantity'], abs_tol=1e-9)):
            raise ValueError('unproven_component_identity')
        units.update(current)
        rows.append({'raw_line_id': key, 'quantity': amount, 'unit_ids': sorted(current)})
    if not rows:
        raise ValueError('missing_actual_returns')
    plan = {'finished_unit_ids': sorted(selected), 'components': sorted(rows, key=lambda row: row['raw_line_id']),
            'actual_return': True}
    if finished_quantity is not None:
        plan['finished_quantity'] = finished_quantity
    return plan


def explicit_unit_ids(commands, current=()):
    """Accept only relation selection; never execute nested identity mutations."""
    selected = _ids(list(current))
    if not isinstance(commands, (list, tuple)):
        raise ValueError('invalid_selection_commands')
    for command in commands:
        if not isinstance(command, (list, tuple)) or not command:
            raise ValueError('invalid_selection_command')
        if command[0] == 6 and len(command) == 3 and command[1] == 0:
            selected = _ids(command[2])
        elif command[0] == 5 and len(command) in (1, 2, 3):
            selected.clear()
        elif command[0] == 4 and len(command) in (2, 3):
            selected.add(_id(command[1]))
        elif command[0] == 3 and len(command) in (2, 3):
            selected.discard(_id(command[1]))
        else:
            raise ValueError('identity_mutation_forbidden')
    return sorted(selected)


def plan_defect_claim(scopes, selections, previous=()):
    """Reserve explicit bad pieces against approved scope and existing claims.

    `previous` includes pending and executed claims; only cancelled claims with
    no stock document release their claim. This is validation of a decision,
    not a second stock balance or proof that a quant still exists.
    """
    sources, scope_units = {}, set()
    for scope in scopes:
        key = _id(scope['id'])
        if key in sources:
            raise ValueError('duplicate_source')
        quantity = _amount(scope['quantity'], pieces=True)
        units = _ids(scope.get('held_unit_ids', []))
        if units and (not scope.get('unit_stock_proven') or len(units) != quantity):
            raise ValueError('unproven_bad_units')
        if scope.get('unit_stock_proven') and not units:
            raise ValueError('missing_bad_units')
        if units & scope_units:
            raise ValueError('ambiguous_bad_unit_source')
        scope_units.update(units)
        sources[key] = (scope, quantity, units)
    if not sources or not selections:
        raise ValueError('empty_claim')
    occupied, occupied_units = defaultdict(float), set()

    def consume(selection):
        source_id = _id(selection['source_line_id'])
        if source_id not in sources:
            raise ValueError('foreign_source')
        scope, available, pool = sources[source_id]
        quantity = _amount(selection['quantity'], pieces=True)
        selected = _ids(selection.get('unit_ids', []))
        if pool:
            if len(selected) != quantity or selected - pool:
                raise ValueError('foreign_or_missing_bad_unit')
        elif selected:
            raise ValueError('unproven_physical_id')
        if scope.get('tracking') == 'serial' and (available != 1 or quantity != 1):
            raise ValueError('unproven_serial_scope')
        if selected & occupied_units:
            raise ValueError('physical_unit_already_claimed')
        occupied[source_id] += quantity
        occupied_units.update(selected)
        if occupied[source_id] > available:
            raise ValueError('quantity_already_claimed')
        return {'source_line_id': source_id, 'quantity': quantity, 'unit_ids': sorted(selected)}

    seen_claims = set()
    for claim in previous:
        claim_id = _id(claim['id'])
        if claim_id in seen_claims:
            raise ValueError('duplicate_claim')
        seen_claims.add(claim_id)
        if claim['state'] == 'cancelled':
            if claim.get('stock_document_id'):
                raise ValueError('cancelled_posted_claim')
            continue
        if claim['state'] not in ('draft', 'confirmed', 'done'):
            raise ValueError('invalid_claim_state')
        if claim['state'] == 'done':
            _id(claim.get('stock_document_id'))
        elif claim.get('stock_document_id'):
            raise ValueError('unproven_claim_state')
        if not claim['selections']:
            raise ValueError('empty_previous_claim')
        for selection in claim['selections']:
            consume(selection)
    result = [consume(selection) for selection in selections]
    if len({row['source_line_id'] for row in result}) != len(result):
        raise ValueError('duplicate_selection_source')
    return sorted(result, key=lambda row: row['source_line_id'])


def plan_component_recovery(raw_lines, compositions, selected_unit_ids, recovered=()):
    """Recover exact explicitly attributed components of selected finished IDs.

    Every child composition references actual done raw lines. Complete coverage
    is required before partial recovery; no ordinal, FIFO, BoM ratio or lot-name
    matching can supply missing composition. `recovered` contains prior plans.
    """
    raw = {}
    production, company = set(), set()
    for line in raw_lines:
        key = _id(line['id'])
        if key in raw:
            raise ValueError('duplicate_raw_line')
        production.add(_id(line['production_id']))
        company.add(_id(line['company_id']))
        _id(line['product_id'])
        _id(line['uom_id'])
        _amount(line['quantity'])
        if line['state'] != 'done' or line['tracking'] not in ('none', 'lot', 'serial'):
            raise ValueError('unproven_raw_line')
        if line['tracking'] != 'none':
            _id(line['lot_id'])
        if line['tracking'] == 'serial' and not isclose(
                line['quantity'], _amount(line['unit_quantity']), rel_tol=0, abs_tol=1e-9):
            raise ValueError('unproven_serial_component')
        units = _ids(line.get('unit_ids', []))
        if units:
            if not isclose(_amount(line['unit_quantity']) * len(units), line['quantity'], rel_tol=0, abs_tol=1e-9):
                raise ValueError('unproven_raw_unit_coverage')
        raw[key] = line
    if not raw or len(production) != 1 or len(company) != 1:
        raise ValueError('foreign_or_missing_consumption')
    children, assigned_units = {}, set()
    assigned_quantity = defaultdict(float)
    for child in compositions:
        child_id = _id(child['id'])
        if child_id in children:
            raise ValueError('duplicate_child')
        if _id(child['production_id']) not in production or _id(child['company_id']) not in company:
            raise ValueError('foreign_child')
        rows, used_lines = [], set()
        for row in child['components']:
            line_id = _id(row['raw_line_id'])
            if line_id not in raw or line_id in used_lines:
                raise ValueError('foreign_or_duplicate_component_line')
            used_lines.add(line_id)
            quantity = _amount(row['quantity'])
            if raw[line_id]['tracking'] == 'serial' and not isclose(
                    quantity, raw[line_id]['quantity'], rel_tol=0, abs_tol=1e-9):
                raise ValueError('split_serial_component')
            unit_ids = _ids(row.get('unit_ids', []))
            pool = _ids(raw[line_id].get('unit_ids', []))
            if pool:
                if (not unit_ids or unit_ids - pool or unit_ids & assigned_units
                        or not isclose(len(unit_ids) * raw[line_id]['unit_quantity'], quantity, rel_tol=0, abs_tol=1e-9)):
                    raise ValueError('unproven_or_shared_component_identity')
            elif unit_ids:
                raise ValueError('unproven_component_identity')
            assigned_units.update(unit_ids)
            assigned_quantity[line_id] += quantity
            rows.append({'raw_line_id': line_id, 'quantity': quantity, 'unit_ids': sorted(unit_ids)})
        if not rows:
            raise ValueError('missing_child_composition')
        children[child_id] = rows
    if (any(not isclose(assigned_quantity[key], line['quantity'], rel_tol=0, abs_tol=1e-9) for key, line in raw.items())
            or assigned_units != {unit for line in raw.values() for unit in line.get('unit_ids', [])}):
        raise ValueError('incomplete_or_excess_composition')

    def expected(unit_ids):
        ids = _ids(unit_ids)
        if not ids or ids - children.keys():
            raise ValueError('foreign_or_missing_finished_identity')
        amounts, units = defaultdict(float), defaultdict(set)
        for key in ids:
            for row in children[key]:
                amounts[row['raw_line_id']] += row['quantity']
                units[row['raw_line_id']].update(row['unit_ids'])
        return {'finished_unit_ids': sorted(ids), 'components': [
            {'raw_line_id': key, 'quantity': amounts[key], 'unit_ids': sorted(units[key])}
            for key in sorted(amounts)]}

    previously_used = set()
    for old in recovered:
        old_ids = _ids(old['finished_unit_ids'])
        if old_ids & previously_used or old != expected(old['finished_unit_ids']):
            raise ValueError('unproven_previous_recovery')
        previously_used.update(old_ids)
    selected = _ids(selected_unit_ids)
    if selected & previously_used:
        raise ValueError('finished_identity_already_recovered')
    return expected(selected_unit_ids)
