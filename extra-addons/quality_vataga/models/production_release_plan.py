"""Pure, conservative allocation of completed QC facts to posted MRP sources.

sample_number is deliberately not an input: ordinal numbers cannot identify
the same physical item across checks. A confirmed serial or explicitly scanned
physical unit can do that; callers without physical IDs retain B1 behavior.
All quantities here are whole pieces, never rounded stock quantities.
"""
import math
from collections import defaultdict


def plan_production_release(sources, checks, required_points, tracking, *, unit_sources=None,
                            require_unit_identity=False, parent_trace_complete=True, require_stock_unit_proof=False):
    result = {'ready': False, 'produced': 0, 'good': 0, 'bad': 0, 'unidentified': 0,
              'allocations': {}, 'reasons': [], 'lots': []}

    def stop(reason):
        result.update(ready=False, good=0, bad=0, unidentified=0,
                      allocations={}, lots=[], reasons=[reason])
        result.pop('unit_allocations', None)
        return result

    def pieces(value):
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value) and value > 0 and value == int(value))

    if tracking not in ('none', 'lot', 'serial') or not required_points or not sources:
        return stop('missing_scope')
    if not parent_trace_complete:
        return stop('parent_trace_required')
    required = set(required_points)
    by_lot = defaultdict(list)
    source_ids = set()
    for source in sources:
        if not source.get('id') or source['id'] in source_ids or not pieces(source.get('quantity')):
            return stop('invalid_source')
        if tracking != 'none' and not source.get('lot_id'):
            return stop('missing_identity')
        source_ids.add(source['id'])
        by_lot[source.get('lot_id') or 0].append(source)
        result['produced'] += int(source['quantity'])
    # The existing matrix records its immutable lot when samples are initialized.
    # Before then an unfinished QC may legitimately have no lot yet.
    if any(check.get('state') not in ('pass', 'fail') for check in checks):
        return stop('pending_checks')
    by_check = defaultdict(dict)
    for check in checks:
        lot = check.get('lot_id') or 0
        point = check.get('point_id')
        if lot not in by_lot or point not in required or point in by_check[lot]:
            return stop('ambiguous_checks')
        by_check[lot][point] = check
    # Finish the whole mandatory scope before allocating any source line.
    for lot, lines in by_lot.items():
        quantity = sum(int(line['quantity']) for line in lines)
        if set(by_check[lot]) != required:
            return stop('missing_checks')
        if tracking == 'serial' and (quantity != 1 or len(lines) != 1):
            return stop('ambiguous_serial')
        for check in by_check[lot].values():
            samples = check.get('samples', [])
            if check.get('state') not in ('pass', 'fail'):
                return stop('pending_checks')
            if (not check.get('structure_valid') or not check.get('equipment_complete')
                    or check.get('automatic_count') != quantity or len(samples) != quantity):
                return stop('invalid_matrix')
            ids = [sample.get('id') for sample in samples]
            if not all(ids) or len(set(ids)) != len(ids):
                return stop('invalid_matrix')
            if any(not sample.get('complete') or sample.get('result') not in ('pass', 'fail')
                   for sample in samples):
                return stop('pending_samples')
            if check['state'] == 'pass' and any(sample['result'] != 'pass' for sample in samples):
                return stop('inconsistent_pass')
    result['ready'] = True
    identified = unit_sources is not None or require_unit_identity
    units = {}
    if identified:
        if not unit_sources:
            return stop('unit_identity_required')
        for item in unit_sources:
            key = item.get('id')
            if (not isinstance(key, int) or isinstance(key, bool) or key <= 0
                    or key in units or not isinstance(item.get('source_id'), int)
                    or isinstance(item.get('source_id'), bool) or item['source_id'] not in source_ids
                    or not isinstance(item.get('lot_id'), int) or isinstance(item.get('lot_id'), bool)
                    or item.get('state') != 'quarantine'):
                return stop('invalid_unit_identity')
            source = next(line for line in sources if line['id'] == item['source_id'])
            if (item.get('lot_id') != source.get('lot_id') or source.get('owner_id')
                    or source.get('package_id')):
                return stop('invalid_unit_identity')
            units[key] = item
        for source in sources:
            if sum(item['source_id'] == source['id'] for item in units.values()) != source['quantity']:
                return stop('invalid_unit_identity')
            if require_stock_unit_proof and (not source.get('unit_stock_proven')
                    or set(source.get('held_unit_ids', [])) != {
                        key for key, item in units.items() if item['source_id'] == source['id']}):
                return stop('unit_stock_proof_required')
        for lot, lot_checks in by_check.items():
            expected = {key for key, item in units.items() if item.get('lot_id') == lot}
            for check in lot_checks.values():
                actual = [sample.get('unit_id') for sample in check['samples']]
                if not all(actual):
                    return stop('unit_identity_required')
                if (any(not isinstance(key, int) or isinstance(key, bool) for key in actual)
                        or len(set(actual)) != len(actual) or set(actual) != expected):
                    return stop('invalid_unit_identity')
        result['unit_allocations'] = {}
    for lot, lines in by_lot.items():
        quantity = sum(int(line['quantity']) for line in lines)
        lot_checks = list(by_check[lot].values())
        all_pass = all(check['state'] == 'pass' for check in lot_checks)
        good = bad = unidentified = 0
        reason = False
        if identified:
            by_unit = [{sample['unit_id']: sample['result'] for sample in check['samples']}
                       for check in lot_checks]
            identities = {key for key, item in units.items() if item.get('lot_id') == lot}
            failed = {key for key in identities if any(values[key] == 'fail' for values in by_unit)}
            if not all_pass and any(check['state'] == 'fail' and all(
                    sample['result'] == 'pass' for sample in check['samples']) for check in lot_checks):
                unidentified = quantity
                reason = 'global_fail_without_failed_item'
            else:
                permitted = identities - failed
                good, bad = len(permitted), len(failed)
                for line in lines:
                    allowed = sorted(key for key in permitted if units[key]['source_id'] == line['id'])
                    # Only a runtime proof of current ID coverage AND native
                    # quants can distinguish receipts sharing one quarantine key.
                    covered_source = {key for key, item in units.items() if item['source_id'] == line['id']}
                    stock_proven = (line.get('unit_stock_proven')
                                    and set(line.get('held_unit_ids', [])) == covered_source)
                    if allowed and len(allowed) != line['quantity'] and not (line.get('exclusive') or stock_proven):
                        return stop('shared_quarantine_identity')
                    if (allowed and len(allowed) != line['quantity']
                            and not line.get('partial_representable', False)):
                        return stop('unrepresentable_quantity')
                    if allowed:
                        result['allocations'][line['id']] = len(allowed)
                        result['unit_allocations'][line['id']] = allowed
        elif all_pass:
            good = quantity
            for line in lines:
                result['allocations'][line['id']] = int(line['quantity'])
        elif tracking == 'serial':
            # Every check above is for this exact serial and exactly one item.
            bad = 1
        elif len(lot_checks) == 1:
            samples = lot_checks[0]['samples']
            bad = sum(sample['result'] == 'fail' for sample in samples)
            if not bad:  # A global FAIL cannot silently become a full release.
                unidentified = quantity
                reason = 'global_fail_without_failed_item'
            else:
                good = quantity - bad
                if good:
                    if len(lines) != 1:
                        reason = 'ambiguous_source_lines'
                    elif not lines[0].get('exclusive'):
                        reason = 'shared_quarantine_identity'
                    elif not lines[0].get('partial_representable', False):
                        reason = 'unrepresentable_quantity'
                    else:
                        result['allocations'][lines[0]['id']] = good
        else:
            # A whole failing matrix proves every item failed. Otherwise no
            # union/intersection of physical items can be inferred from counts.
            if any(all(sample['result'] == 'fail' for sample in check['samples'])
                   for check in lot_checks):
                bad = quantity
            else:
                unidentified = quantity
                reason = 'unit_identity_required'
        result['good'] += good
        result['bad'] += bad
        result['unidentified'] += unidentified
        if reason and reason not in result['reasons']:
            result['reasons'].append(reason)
        entry = {'lot_id': lot, 'quantity': quantity, 'good': good,
                 'bad': bad, 'unidentified': unidentified, 'reason': reason}
        if identified:
            entry.update(good_unit_ids=sorted(permitted) if not unidentified else [],
                         bad_unit_ids=sorted(failed) if not unidentified else [])
        result['lots'].append(entry)
    assert result['good'] + result['bad'] + result['unidentified'] == result['produced']
    return result
