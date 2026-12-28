"""Prove a C residual from immutable B facts, never from a requested quantity."""
import math


def residual_scope(snapshot, current_sources, released, tracking, *, single_repair=False):
    """Return exact whole-piece source scopes, or reject the entire decision.

    released maps source line IDs to quantities reconstructed from done release
    lines. There is deliberately no sample-number or requested-quantity input.
    """
    # Native repair without labels freezes an empty unit list even in lot
    # mode. Only the caller that verified a completed one-piece repair can
    # select this path. Never infer it from a missing or damaged ID list.
    if single_repair:
        if (not isinstance(snapshot, dict) or snapshot.get('unit_sources') != []
                or tracking not in ('none', 'lot') or released
                or len(snapshot.get('sources', [])) != 1 or len(current_sources) != 1
                or snapshot['sources'][0].get('quantity') != 1
                or snapshot['plan'].get('produced') != 1 or snapshot['plan'].get('bad') != 1
                or len(snapshot['plan'].get('lots', [])) != 1
                or 'unit_allocations' in snapshot['plan']
                or any('bad_unit_ids' in lot or 'good_unit_ids' in lot for lot in snapshot['plan']['lots'])
                or any(row.get('held_unit_ids') or row.get('unit_stock_proven')
                       for row in snapshot['sources'] + current_sources)
                or any(sample.get('unit_id') for check in snapshot['checks'] for sample in check['samples'])):
            raise ValueError('invalid_unit_identity')
    elif isinstance(snapshot, dict) and 'unit_sources' in snapshot:
        return identified_residual_scope(snapshot, current_sources, released, tracking)

    def whole(value):
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value) and value >= 0 and value == int(value))

    if not isinstance(snapshot, dict) or not snapshot.get('plan', {}).get('ready'):
        raise ValueError('missing_disposition')
    plan = snapshot['plan']
    if plan.get('unidentified') or plan.get('reasons') or tracking not in ('none', 'lot', 'serial'):
        raise ValueError('unidentified')
    sources = snapshot.get('sources', [])
    current = {source['id']: source for source in current_sources}
    if not sources or len(current) != len(current_sources) or set(current) != {s['id'] for s in sources}:
        raise ValueError('changed_source')
    identity = ('id', 'move_id', 'company_id', 'product_id', 'lot_id', 'package_id', 'owner_id', 'quantity')
    lots = {lot['lot_id'] or 0: lot for lot in plan.get('lots', [])}
    allocations = {int(key): value for key, value in plan.get('allocations', {}).items()}
    if set(released) - set(current) or set(allocations) - set(current):
        raise ValueError('changed_release')
    seen = set()
    scopes = []
    total = 0
    for source in sources:
        actual = current[source['id']]
        if any(actual.get(key) != source.get(key) for key in identity):
            raise ValueError('changed_source')
        quantity = source.get('quantity')
        permitted = allocations.get(source['id'], 0)
        moved = released.get(source['id'], 0)
        if not all(whole(value) for value in (quantity, permitted, moved)) or moved != permitted or moved > quantity:
            raise ValueError('changed_release')
        total += quantity
        remaining = quantity - moved
        if not remaining:
            continue
        lot_id = source.get('lot_id') or 0
        bad_ids = lots.get(lot_id, {}).get('bad_unit_ids', [])
        held_ids = actual.get('held_unit_ids', [])
        unit_proven = (actual.get('unit_stock_proven') and len(bad_ids) == remaining
                       and len(set(bad_ids)) == len(bad_ids) and set(held_ids) == set(bad_ids)
                       and all(isinstance(key, int) and not isinstance(key, bool) and key > 0 for key in bad_ids))
        if bad_ids and not unit_proven:
            raise ValueError('unproven_unit_stock')
        if lot_id in seen or not (actual.get('exclusive') or unit_proven or single_repair) or source.get('package_id') or source.get('owner_id'):
            raise ValueError('ambiguous_identity')
        if tracking != 'none' and not lot_id:
            raise ValueError('ambiguous_identity')
        if tracking == 'serial' and (quantity != 1 or remaining != 1):
            raise ValueError('ambiguous_identity')
        lot = lots.get(lot_id, {})
        if lot.get('unidentified') or lot.get('quantity') != quantity or lot.get('bad') != remaining:
            raise ValueError('unproven_bad')
        seen.add(lot_id)
        scope = dict(source, quantity=remaining)
        if unit_proven and (not actual.get('exclusive') or source.get('unit_stock_proven')):
            scope.update(unit_stock_proven=True, held_unit_ids=sorted(held_ids))
        else:
            scope.pop('unit_stock_proven', None)
            scope.pop('held_unit_ids', None)
        scopes.append(scope)
    if total != plan.get('produced') or sum(s['quantity'] for s in scopes) != plan.get('bad'):
        raise ValueError('unproven_bad')
    if not scopes:
        raise ValueError('no_residual')
    return sorted(scopes, key=lambda source: source['id'])


def identified_residual_scope(snapshot, current_sources, released, tracking):
    """Several actual one-ID receipts may share a lot, without ordinal mapping."""
    def whole(value):
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value) and value >= 0 and value == int(value))

    def identifier(value):
        return isinstance(value, int) and not isinstance(value, bool) and value > 0

    plan = snapshot.get('plan', {})
    if (not plan.get('ready') or plan.get('unidentified') or plan.get('reasons') or tracking not in ('lot', 'serial')
            or not all(whole(plan.get(key)) for key in ('produced', 'good', 'bad'))):
        raise ValueError('missing_disposition')
    frozen = snapshot.get('sources', [])
    current = {source['id']: source for source in current_sources}
    sources = {source['id']: source for source in frozen}
    if not sources or len(sources) != len(frozen) or len(current) != len(current_sources) or set(sources) != set(current):
        raise ValueError('changed_source')
    identity = ('id', 'move_id', 'company_id', 'product_id', 'lot_id', 'package_id', 'owner_id', 'quantity')
    units = {}
    for unit in snapshot.get('unit_sources', []):
        key, source_id = unit.get('id'), unit.get('source_id')
        if (not identifier(key) or key in units or not identifier(source_id) or source_id not in sources
                or unit.get('state') != 'quarantine' or unit.get('lot_id') != sources[source_id].get('lot_id')):
            raise ValueError('invalid_unit_identity')
        units[key] = source_id
    good, bad, lots = set(), set(), set()
    for lot in plan.get('lots', []):
        lot_id = lot.get('lot_id')
        good_ids, bad_ids = lot.get('good_unit_ids', []), lot.get('bad_unit_ids', [])
        group = {key for key, source_id in units.items() if sources[source_id].get('lot_id') == lot_id}
        if (not identifier(lot_id) or lot_id in lots or not group or (tracking == 'serial' and len(group) != 1)
                or not all(identifier(key) for key in good_ids + bad_ids)
                or len(set(good_ids)) != len(good_ids) or len(set(bad_ids)) != len(bad_ids)
                or set(good_ids) & set(bad_ids) or set(good_ids) | set(bad_ids) != group
                or lot.get('quantity') != len(group) or lot.get('good') != len(good_ids)
                or lot.get('bad') != len(bad_ids) or lot.get('unidentified')):
            raise ValueError('invalid_unit_identity')
        lots.add(lot_id)
        good.update(good_ids)
        bad.update(bad_ids)
    if (good | bad != set(units) or not units or plan.get('produced') != len(units)
            or plan.get('good') != len(good) or plan.get('bad') != len(bad)):
        raise ValueError('unproven_bad')
    allocations = {int(key): value for key, value in plan.get('allocations', {}).items()}
    unit_allocations = {int(key): value for key, value in plan.get('unit_allocations', {}).items()}
    if set(released) - set(sources) or set(allocations) - set(sources) or set(unit_allocations) - set(sources):
        raise ValueError('changed_release')
    scopes = []
    for source_id, source in sources.items():
        actual = current[source_id]
        group = {key for key, value in units.items() if value == source_id}
        permitted, held = group & good, group & bad
        moved = released.get(source_id, 0)
        if (any(source.get(key) != actual.get(key) for key in identity)
                or not whole(source.get('quantity')) or source['quantity'] != len(group)
                or source.get('owner_id') or source.get('package_id') or not whole(moved)
                or moved != len(permitted) or allocations.get(source_id, 0) != len(permitted)
                or sorted(unit_allocations.get(source_id, [])) != sorted(permitted)):
            raise ValueError('changed_source_or_release')
        if held:
            if not actual.get('unit_stock_proven') or actual.get('held_unit_ids') != sorted(held):
                raise ValueError('unproven_unit_stock')
            scopes.append(dict(source, quantity=len(held), unit_stock_proven=True, held_unit_ids=sorted(held)))
    if not scopes:
        raise ValueError('no_residual')
    return sorted(scopes, key=lambda source: source['id'])
