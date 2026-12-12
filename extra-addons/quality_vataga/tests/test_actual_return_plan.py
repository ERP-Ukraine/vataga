import importlib.util
from pathlib import Path
import unittest

try:
    from ..models.production_disassembly_plan import plan_actual_component_recovery
except ImportError:
    spec = importlib.util.spec_from_file_location('actual_return_planner',
        Path(__file__).parents[1] / 'models/production_disassembly_plan.py')
    planner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(planner)
    plan_actual_component_recovery = planner.plan_actual_component_recovery


class TestActualReturnPlan(unittest.TestCase):
    def setUp(self):
        self.sources = [dict(id=11, quantity=12, rounding=.01, tracking='none', expected_unit_ids=[])]

    def plan(self, quantity=4, **overrides):
        row = dict(raw_line_id=11, quantity=quantity, unit_ids=[])
        row.update(overrides)
        return plan_actual_component_recovery(self.sources, [row], [101])

    def test_one_selected_unit_needs_no_composition_of_other_outputs(self):
        self.assertEqual(self.plan(), {'finished_unit_ids': [101],
            'components': [{'raw_line_id': 11, 'quantity': 4, 'unit_ids': []}], 'actual_return': True})

    def test_actual_return_need_not_equal_proportional_consumption(self):
        self.assertEqual(self.plan(2.75)['components'][0]['quantity'], 2.75)

    def test_zero_nonrecovered_component_is_not_returned(self):
        sources = self.sources + [dict(id=12, quantity=3, rounding=1)]
        plan = plan_actual_component_recovery(sources,
            [dict(raw_line_id=11, quantity=4), dict(raw_line_id=12, quantity=0)], [101])
        self.assertEqual(len(plan['components']), 1)

    def test_invalid_or_excess_quantity_rejected(self):
        for quantity in (-1, float('nan'), float('inf'), True, 13, .001):
            with self.subTest(quantity=quantity), self.assertRaises(ValueError):
                self.plan(quantity)

    def test_empty_return_uses_scrap_instead(self):
        with self.assertRaisesRegex(ValueError, 'missing_actual_returns'):
            self.plan(0)

    def test_foreign_or_duplicate_source_rejected(self):
        with self.assertRaises(ValueError):
            self.plan(raw_line_id=99)
        with self.assertRaises(ValueError):
            plan_actual_component_recovery(self.sources,
                [dict(raw_line_id=11, quantity=1), dict(raw_line_id=11, quantity=1)], [101])

    def test_physical_parents_cannot_be_guessed_or_split(self):
        self.sources[0].update(identified=True, expected_unit_ids=[901], unit_quantity=1)
        self.assertEqual(self.plan(1, unit_ids=[901])['components'][0]['unit_ids'], [901])
        for amount, ids in ((1, []), (1, [902]), (.5, [901]), (2, [901])):
            with self.subTest(amount=amount, ids=ids), self.assertRaises(ValueError):
                self.plan(amount, unit_ids=ids)

    def test_same_physical_parent_cannot_return_twice(self):
        sources = [dict(id=i, quantity=1, rounding=1, identified=True, expected_unit_ids=[901], unit_quantity=1)
                   for i in (11, 12)]
        with self.assertRaises(ValueError):
            plan_actual_component_recovery(sources,
                [dict(raw_line_id=i, quantity=1, unit_ids=[901]) for i in (11, 12)], [101])

    def test_serial_component_is_indivisible(self):
        self.sources[0].update(quantity=1, rounding=.01, tracking='serial', unit_quantity=1)
        with self.assertRaises(ValueError):
            self.plan(.5)

    def test_finished_identifiers_must_be_explicit_unique_ids(self):
        for selected in ([], [True], [101, 101], [0]):
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                plan_actual_component_recovery(self.sources, [dict(raw_line_id=11, quantity=1)], selected)

    def test_quantitative_scope_has_no_invented_physical_identifiers(self):
        plan = plan_actual_component_recovery(self.sources, [dict(raw_line_id=11, quantity=2)], [], finished_quantity=1)
        self.assertEqual(plan['finished_unit_ids'], [])
        self.assertEqual(plan['finished_quantity'], 1)

    def test_quantity_scope_cannot_mask_missing_required_ids_by_default(self):
        with self.assertRaisesRegex(ValueError, 'missing_finished_identity'):
            plan_actual_component_recovery(self.sources, [dict(raw_line_id=11, quantity=2)], [])
        with self.assertRaises(ValueError):
            plan_actual_component_recovery(self.sources, [dict(raw_line_id=11, quantity=2)], [101], finished_quantity=1)
