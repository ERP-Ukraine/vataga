"""Plan a recall from proven consumption and native quant facts, never balances.

This module cannot reserve, move, create identities or recover consumed parts.
All quantities are in the product's native UoM. Posting must re-prove this plan.
"""
from math import isclose, isfinite


def _quantity(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError('invalid_quantity')
    return value


def plan_component_recall(consumed, quants, units=()):
    required = ('id', 'production_id', 'company_id', 'warehouse_id', 'product_id', 'lot_id')
    if (any(not isinstance(consumed.get(key), int) or isinstance(consumed[key], bool)
            or consumed[key] <= 0 for key in required)
            or consumed.get('state') != 'done' or _quantity(consumed.get('quantity')) <= 0
            or consumed.get('tracking') not in ('lot', 'serial')):
        raise ValueError('unproven_consumption')
    keys = ('company_id', 'product_id', 'lot_id')
    if len({row['id'] for row in quants}) != len(quants):
        raise ValueError('duplicate_quant')
    if len({row['id'] for row in units}) != len(units):
        raise ValueError('duplicate_unit')
    selected, excluded = [], []
    for quant in sorted(quants, key=lambda row: row['id']):
        quantity = _quantity(quant['quantity'])
        reserved = _quantity(quant['reserved_quantity'])
        if any(quant.get(key) != consumed[key] for key in keys):
            excluded.append({'quant_id': quant['id'], 'reason': 'other_scope', 'quantity': quantity})
            continue
        if (quant.get('warehouse_id') != consumed['warehouse_id'] or quant.get('usage') != 'internal'
                or quant.get('quarantine')):
            excluded.append({'quant_id': quant['id'], 'reason': 'other_location', 'quantity': quantity})
            continue
        # Native supplier/production virtual counterparts may legitimately be
        # negative. They are evidence outside this CAB-stock move, not stock
        # eligible for recovery. Only source balances must be nonnegative.
        if quantity < 0 or reserved < 0 or reserved > quantity + 1e-9:
            raise ValueError('unproven_quant_balance')
        if reserved:
            excluded.append({'quant_id': quant['id'], 'reason': 'reserved', 'quantity': reserved})
        free = quantity - reserved
        if free <= 1e-9:
            continue
        if quant.get('package_id') and reserved:
            raise ValueError('partially_reserved_package')
        unit_ids = []
        if consumed.get('unit_controlled'):
            pool = [unit for unit in units if unit.get('location_id') == quant['location_id']
                    and unit.get('owner_id', False) == quant.get('owner_id', False)
                    and unit.get('package_id', False) == quant.get('package_id', False)
                    and all(unit.get(key) == consumed[key] for key in keys)]
            if (not isclose(quantity, len(pool), abs_tol=1e-9)
                    or any(unit.get('state') != 'active' or not unit.get('proven_line_id') for unit in pool)
                    or not isclose(reserved, sum(bool(unit.get('reserved')) for unit in pool), abs_tol=1e-9)):
                raise ValueError('unproven_physical_coverage')
            unit_ids = sorted(unit['id'] for unit in pool if not unit.get('reserved'))
            if not isclose(free, len(unit_ids), abs_tol=1e-9):
                raise ValueError('unproven_physical_coverage')
        if consumed['tracking'] == 'serial' and (not isclose(free, 1, abs_tol=1e-9) or selected):
            raise ValueError('unproven_serial_balance')
        selected.append({key: quant.get(key, False) for key in
                         ('id', 'location_id', 'package_id', 'owner_id')} | {
            'quantity': free, 'unit_ids': unit_ids})
    if not selected:
        raise ValueError('no_free_component_stock')
    return {'consumption_line_id': consumed['id'], 'production_id': consumed['production_id'],
            **{key: consumed[key] for key in keys}, 'warehouse_id': consumed['warehouse_id'],
            'sources': selected, 'excluded': excluded,
            'quantity': sum(row['quantity'] for row in selected),
            'unit_ids': sorted(uid for row in selected for uid in row['unit_ids'])}
