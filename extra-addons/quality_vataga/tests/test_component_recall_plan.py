"""Independent safety examples: native free stock is not the MO consumption."""
import unittest
import importlib.util
from copy import deepcopy
from pathlib import Path

try:
    from ..models.component_recall_plan import plan_component_recall
except ImportError:
    spec = importlib.util.spec_from_file_location(
        'component_recall_plan', Path(__file__).parents[1] / 'models/component_recall_plan.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    plan_component_recall = module.plan_component_recall


class TestComponentRecallPlan(unittest.TestCase):
    def setUp(self):
        self.consumed = dict(id=11, production_id=20, company_id=1, warehouse_id=2,
                             product_id=30, lot_id=40, state='done', quantity=2,
                             tracking='lot', unit_controlled=False)
        self.quant = dict(id=50, company_id=1, warehouse_id=2, product_id=30, lot_id=40,
                          location_id=60, usage='internal', quarantine=False,
                          quantity=7, reserved_quantity=2, owner_id=False, package_id=False)

    def test_recall_free_five_does_not_recreate_consumed_two(self):
        result = plan_component_recall(self.consumed, [self.quant])
        self.assertEqual(result['quantity'], 5)
        self.assertEqual(result['sources'][0]['quantity'], 5)
        self.assertEqual(result['excluded'], [dict(quant_id=50, reason='reserved', quantity=2)])

    def test_other_warehouse_company_lot_and_quarantine_are_not_moved(self):
        others = [dict(self.quant, id=51, warehouse_id=3), dict(self.quant, id=52, company_id=2),
                  dict(self.quant, id=53, lot_id=41), dict(self.quant, id=54, quarantine=True)]
        result = plan_component_recall(self.consumed, [self.quant] + others)
        self.assertEqual([row['id'] for row in result['sources']], [50])
        self.assertEqual(len(result['excluded']), 5)

    def test_native_negative_supplier_counterpart_is_not_a_negative_cab_source(self):
        supplier = dict(self.quant, id=51, usage='supplier', warehouse_id=False, quantity=-7, reserved_quantity=0)
        produced = dict(self.quant, id=52, usage='production', warehouse_id=False, quantity=2, reserved_quantity=0)
        self.assertEqual(plan_component_recall(self.consumed, [supplier, self.quant, produced])['quantity'], 5)

    def test_lot_name_cannot_substitute_exact_id(self):
        other = dict(self.quant, lot_id=41, lot_name='same printed lot name')
        with self.assertRaisesRegex(ValueError, 'no_free_component_stock'):
            plan_component_recall(self.consumed, [other])

    def test_all_reserved_nothing_to_isolate(self):
        with self.assertRaisesRegex(ValueError, 'no_free_component_stock'):
            plan_component_recall(self.consumed, [dict(self.quant, reserved_quantity=7)])

    def test_unposted_no_lot_and_untracked_consumption_rejected(self):
        for patch in (dict(state='draft'), dict(lot_id=False), dict(tracking='none'), dict(quantity=0)):
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, 'unproven_consumption'):
                plan_component_recall(dict(self.consumed, **patch), [self.quant])

    def test_negative_nonfinite_and_overreserved_balance_rejected(self):
        for patch in (dict(quantity=-1), dict(reserved_quantity=-1), dict(reserved_quantity=8),
                      dict(quantity=float('nan')), dict(quantity=True)):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                plan_component_recall(self.consumed, [dict(self.quant, **patch)])

    def test_owner_package_and_separate_locations_preserved(self):
        quant = dict(self.quant, id=51, location_id=61, owner_id=70, package_id=80,
                     quantity=3, reserved_quantity=0)
        result = plan_component_recall(self.consumed, [quant, self.quant])
        self.assertEqual(result['quantity'], 8)
        self.assertEqual((result['sources'][1]['owner_id'], result['sources'][1]['package_id']), (70, 80))
        self.assertEqual([row['location_id'] for row in result['sources']], [60, 61])

    def test_reserved_package_cannot_be_silently_split_between_locations(self):
        with self.assertRaisesRegex(ValueError, 'partially_reserved_package'):
            plan_component_recall(self.consumed, [dict(self.quant, package_id=80)])

    def test_duplicate_quant_cannot_double_recall(self):
        with self.assertRaisesRegex(ValueError, 'duplicate_quant'):
            plan_component_recall(self.consumed, [self.quant, deepcopy(self.quant)])

    def test_serial_exact_one_and_separate_serial_scope(self):
        consumed = dict(self.consumed, tracking='serial', quantity=1)
        quant = dict(self.quant, quantity=1, reserved_quantity=0)
        self.assertEqual(plan_component_recall(consumed, [quant])['quantity'], 1)
        for quants in ([dict(quant, quantity=2)], [quant, dict(quant, id=51)]):
            with self.assertRaisesRegex(ValueError, 'unproven_serial_balance'):
                plan_component_recall(consumed, quants)

    def _units(self):
        return [dict(id=uid, company_id=1, product_id=30, lot_id=40, location_id=60,
                     state='active', proven_line_id=100 + uid, reserved=uid < 3,
                     owner_id=False, package_id=False) for uid in range(1, 8)]

    def test_exact_ids_exclude_reserved_without_ordinal_mapping(self):
        result = plan_component_recall(dict(self.consumed, unit_controlled=True), [self.quant], self._units()[::-1])
        self.assertEqual(result['unit_ids'], [3, 4, 5, 6, 7])
        self.assertEqual(result['quantity'], 5)

    def test_terminal_missing_or_anonymous_reserved_identity_rejected(self):
        for patch in (dict(state='scrapped'), dict(proven_line_id=False), dict(reserved=False)):
            units = self._units()
            units[0].update(patch)
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, 'unproven_physical_coverage'):
                plan_component_recall(dict(self.consumed, unit_controlled=True), [self.quant], units)
        with self.assertRaisesRegex(ValueError, 'unproven_physical_coverage'):
            plan_component_recall(dict(self.consumed, unit_controlled=True), [self.quant], self._units()[:-1])

    def test_other_lot_identity_cannot_cover_same_named_lot(self):
        units = self._units()
        units[-1]['lot_id'] = 41
        with self.assertRaisesRegex(ValueError, 'unproven_physical_coverage'):
            plan_component_recall(dict(self.consumed, unit_controlled=True), [self.quant], units)

    def test_inputs_and_consumption_quantity_are_immutable(self):
        facts = deepcopy((self.consumed, [self.quant], self._units()))
        plan_component_recall(*facts)
        self.assertEqual(facts, (self.consumed, [self.quant], self._units()))


if __name__ == '__main__':
    unittest.main()
