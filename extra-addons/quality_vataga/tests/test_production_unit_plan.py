"""Physical IDs, not matrix ordinals, determine release across operations."""
import copy
import importlib.util
from pathlib import Path
import unittest

try:
    from ..models.production_release_plan import plan_production_release
except ImportError:
    spec = importlib.util.spec_from_file_location(
        'production_release_plan', Path(__file__).parents[1] / 'models/production_release_plan.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    plan_production_release = module.plan_production_release


class TestProductionUnitPlan(unittest.TestCase):
    def setUp(self):
        self.sources = [{'id': 1, 'lot_id': 10, 'quantity': 5, 'exclusive': True,
                         'partial_representable': True}]
        self.units = [{'id': key, 'source_id': 1, 'lot_id': 10, 'state': 'quarantine'}
                      for key in (101, 102, 103, 104, 105)]

    def check(self, point, order, failed=(), lot=10):
        return {'id': point, 'point_id': point, 'lot_id': lot,
                'state': 'fail' if failed else 'pass', 'automatic_count': len(order),
                'structure_valid': True, 'equipment_complete': True,
                'samples': [{'id': point * 1000 + index, 'unit_id': key,
                             'result': 'fail' if key in failed else 'pass', 'complete': True}
                            for index, key in enumerate(order, 1)]}

    def plan(self, checks, *, sources=None, units=None, tracking='lot'):
        return plan_production_release(self.sources if sources is None else sources,
                                       checks, [check['point_id'] for check in checks], tracking,
                                       unit_sources=self.units if units is None else units,
                                       require_unit_identity=True)

    def test_same_row_number_in_two_operations_is_not_the_same_failed_item(self):
        # Both first rows fail; their physical labels are different.
        first = self.check(1, [104, 101, 102, 103, 105], [104])
        second = self.check(2, [105, 104, 103, 102, 101], [105])
        result = self.plan([first, second])
        self.assertTrue(result['ready'])
        self.assertEqual((result['good'], result['bad']), (3, 2))
        self.assertEqual(result['unit_allocations'], {1: [101, 102, 103]})
        self.assertEqual(result['lots'][0]['bad_unit_ids'], [104, 105])

    def test_all_pass_after_reordering_releases_all_same_ids(self):
        result = self.plan([self.check(1, [101, 102, 103, 104, 105]),
                            self.check(2, [105, 104, 103, 102, 101])])
        self.assertEqual(result['allocations'], {1: 5})
        self.assertEqual(result['unit_allocations'][1], [101, 102, 103, 104, 105])

    def test_all_fail_holds_every_unit(self):
        result = self.plan([self.check(1, [101, 102, 103, 104, 105], [101, 102, 103, 104, 105])])
        self.assertEqual((result['good'], result['bad']), (0, 5))
        self.assertFalse(result['allocations'])
        self.assertEqual(result['lots'][0]['bad_unit_ids'], [101, 102, 103, 104, 105])

    def test_shared_key_requires_actual_native_stock_coverage(self):
        checks = [self.check(1, [101, 102, 103, 104, 105], [104, 105])]
        source = dict(self.sources[0], exclusive=False)
        self.assertFalse(self.plan(checks, sources=[source])['ready'])
        source.update(unit_stock_proven=True, held_unit_ids=[101, 102, 103, 104, 105])
        self.assertEqual(self.plan(checks, sources=[source])['allocations'], {1: 3})
        source['held_unit_ids'] = [101, 102, 103, 104, 999]
        self.assertFalse(self.plan(checks, sources=[source])['ready'])

    def test_runtime_stock_proof_cannot_be_replaced_by_exclusive_metadata(self):
        checks = [self.check(1, [101, 102, 103, 104, 105])]
        result = plan_production_release(self.sources, checks, [1], 'lot', unit_sources=self.units,
            require_unit_identity=True, require_stock_unit_proof=True)
        self.assertEqual(result['reasons'], ['unit_stock_proof_required'])

    def test_pending_measurement_blocks_all_units(self):
        check = self.check(1, [101, 102, 103, 104, 105], [105])
        check['samples'][0].update(complete=False, result='pending')
        result = self.plan([check])
        self.assertFalse(result['ready'])
        self.assertFalse(result['allocations'])

    def test_missing_scan_binding_cannot_be_inferred(self):
        check = self.check(1, [101, 102, 103, 104, 105])
        check['samples'][0]['unit_id'] = False
        result = self.plan([check])
        self.assertFalse(result['ready'])
        self.assertEqual(result['reasons'], ['unit_identity_required'])

    def test_foreign_and_duplicate_bindings_are_rejected(self):
        for order in ([999, 102, 103, 104, 105], [101, 101, 103, 104, 105],
                      [True, 102, 103, 104, 105], ['101', 102, 103, 104, 105]):
            with self.subTest(order=order):
                result = self.plan([self.check(1, order)])
                self.assertFalse(result['ready'])
                self.assertEqual(result['reasons'], ['invalid_unit_identity'])

    def test_missing_or_extra_units_do_not_match_posted_quantity(self):
        check = self.check(1, [101, 102, 103, 104, 105])
        for units in ([], self.units[:-1], self.units + [dict(self.units[0], id=106)]):
            with self.subTest(quantity=len(units)):
                self.assertFalse(self.plan([check], units=units)['ready'])

    def test_foreign_lot_source_or_duplicate_identity_is_rejected(self):
        check = self.check(1, [101, 102, 103, 104, 105])
        for change in ({'lot_id': 999}, {'source_id': 999}, {'id': 102}, {'id': True},
                       {'source_id': True}, {'lot_id': True}):
            with self.subTest(change=change):
                units = copy.deepcopy(self.units)
                units[0].update(change)
                self.assertFalse(self.plan([check], units=units)['ready'])

    def test_scrapped_disassembled_and_unreceived_units_are_rejected(self):
        check = self.check(1, [101, 102, 103, 104, 105])
        for state in ('scrapped', 'unbuilt', 'registered', 'stock'):
            with self.subTest(state=state):
                units = copy.deepcopy(self.units)
                units[0]['state'] = state
                self.assertFalse(self.plan([check], units=units)['ready'])

    def test_legacy_multiple_operation_behavior_is_unchanged(self):
        checks = [self.check(1, [104, 101, 102, 103, 105], [104]),
                  self.check(2, [105, 104, 103, 102, 101], [105])]
        for check in checks:
            for sample in check['samples']:
                sample.pop('unit_id')
        result = plan_production_release(self.sources, checks, [1, 2], 'lot')
        self.assertEqual((result['good'], result['unidentified']), (0, 5))
        self.assertFalse(result['allocations'])

    def test_multiple_source_lines_require_explicit_unit_provenance(self):
        sources = [dict(self.sources[0], quantity=2), dict(self.sources[0], id=2, quantity=3)]
        units = copy.deepcopy(self.units)
        for unit in units[2:]:
            unit['source_id'] = 2
        result = self.plan([self.check(1, [101, 102, 103, 104, 105], [104, 105])],
                           sources=sources, units=units)
        self.assertEqual(result['allocations'], {1: 2, 2: 1})
        self.assertEqual(result['unit_allocations'], {1: [101, 102], 2: [103]})
        units[0]['source_id'] = 2
        self.assertFalse(self.plan([self.check(1, [101, 102, 103, 104, 105])],
                                   sources=sources, units=units)['ready'])

    def test_multiple_lots_are_not_cross_matched(self):
        sources = [dict(self.sources[0], quantity=1), dict(self.sources[0], id=2, lot_id=11, quantity=1)]
        units = [dict(self.units[0]), dict(self.units[1], source_id=2, lot_id=11)]
        result = plan_production_release(sources, [self.check(1, [101]), self.check(1, [102], lot=11)],
                                         [1], 'lot', unit_sources=units, require_unit_identity=True)
        self.assertEqual(result['unit_allocations'], {1: [101], 2: [102]})

    def test_global_fail_without_measured_failed_item_cannot_release(self):
        check = self.check(1, [101, 102, 103, 104, 105])
        check['state'] = 'fail'
        result = self.plan([check])
        self.assertEqual(result['unidentified'], 5)
        self.assertFalse(result['allocations'])
        self.assertFalse(result['lots'][0]['good_unit_ids'])

    def test_rounding_failure_clears_every_partial_allocation(self):
        sources = [dict(self.sources[0], quantity=2),
                   dict(self.sources[0], id=2, quantity=3, partial_representable=False)]
        units = copy.deepcopy(self.units)
        for unit in units[2:]:
            unit['source_id'] = 2
        result = self.plan([self.check(1, [101, 102, 103, 104, 105], [104, 105])],
                           sources=sources, units=units)
        self.assertFalse(result['ready'])
        self.assertFalse(result['allocations'])
        self.assertNotIn('unit_allocations', result)

    def test_full_release_does_not_require_representable_partial_piece(self):
        sources = [dict(self.sources[0], partial_representable=False)]
        result = self.plan([self.check(1, [101, 102, 103, 104, 105])], sources=sources)
        self.assertTrue(result['ready'])
        self.assertEqual(result['allocations'], {1: 5})

    def test_missing_confirmed_parent_trace_holds_completed_pass(self):
        result = plan_production_release(self.sources,
            [self.check(1, [101, 102, 103, 104, 105])], [1], 'lot',
            unit_sources=self.units, require_unit_identity=True, parent_trace_complete=False)
        self.assertFalse(result['ready'])
        self.assertFalse(result['allocations'])
        self.assertEqual(result['reasons'], ['parent_trace_required'])

    def test_serial_identity_must_still_be_exactly_one(self):
        result = self.plan([self.check(1, [101])], sources=[dict(self.sources[0], quantity=1)],
                           units=[self.units[0]], tracking='serial')
        self.assertEqual(result['unit_allocations'], {1: [101]})
        self.assertFalse(self.plan([self.check(1, [101, 102])],
                                  sources=[dict(self.sources[0], quantity=2)],
                                  units=self.units[:2], tracking='serial')['ready'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
