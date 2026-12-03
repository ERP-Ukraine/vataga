"""D safety examples independent of ORM; posting integration remains required."""
import importlib.util
import unittest
from copy import deepcopy
from pathlib import Path

try:
    from ..models.production_disassembly_plan import explicit_unit_ids, plan_component_recovery, plan_defect_claim
except ImportError:
    spec = importlib.util.spec_from_file_location(
        'production_disassembly_plan', Path(__file__).parents[1] / 'models/production_disassembly_plan.py')
    planner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(planner)
    plan_component_recovery = planner.plan_component_recovery
    plan_defect_claim = planner.plan_defect_claim
    explicit_unit_ids = planner.explicit_unit_ids


class TestDisassemblyPlan(unittest.TestCase):
    def test_native_tag_commands_select_without_mutating_identity(self):
        self.assertEqual(explicit_unit_ids([(6, 0, [104, 105]), (3, 104), (4, 106)]), [105, 106])

    def test_native_tag_clear_then_link_is_explicit(self):
        self.assertEqual(explicit_unit_ids([(5,), (4, 105)], [104]), [105])

    def test_native_tag_nested_create_write_delete_are_rejected(self):
        for command in [(0, 0, {'name': 'Fake'}), (1, 104, {'state': 'active'}), (2, 104), (6, 0, [True])]:
            with self.subTest(command=command), self.assertRaises(ValueError):
                explicit_unit_ids([command])

    def setUp(self):
        self.scopes = [{'id': 10, 'quantity': 2, 'tracking': 'lot',
                        'unit_stock_proven': True, 'held_unit_ids': [104, 105]}]
        self.selection = [{'source_line_id': 10, 'quantity': 1, 'unit_ids': [104]}]
        self.previous = [{'id': 70, 'state': 'confirmed', 'selections': self.selection}]
        self.raw = [dict(id=20, production_id=50, company_id=7, product_id=8, uom_id=1,
                         quantity=1, state='done', tracking='lot', lot_id=80),
                    dict(id=21, production_id=50, company_id=7, product_id=8, uom_id=1,
                         quantity=4, state='done', tracking='lot', lot_id=81)]
        self.compositions = [dict(id=100+i, production_id=50, company_id=7,
                                 components=[dict(raw_line_id=20 if i == 1 else 21, quantity=1)])
                             for i in range(1, 6)]

    def recover(self, selected=(104, 105), recovered=()):
        return plan_component_recovery(self.raw, self.compositions, list(selected), recovered)

    def test_partial_bad_claim(self):
        self.assertEqual(plan_defect_claim(self.scopes, self.selection), self.selection)

    def test_released_physical_id_is_not_bad_scope(self):
        self.selection[0]['unit_ids'] = [101]
        with self.assertRaisesRegex(ValueError, 'foreign_or_missing_bad_unit'):
            plan_defect_claim(self.scopes, self.selection)

    def test_pending_scrap_and_unbuild_cannot_share_unit(self):
        with self.assertRaisesRegex(ValueError, 'already_claimed'):
            plan_defect_claim(self.scopes, self.selection, self.previous)

    def test_distinct_part_remains_available(self):
        selected = [dict(source_line_id=10, quantity=1, unit_ids=[105])]
        self.assertEqual(plan_defect_claim(self.scopes, selected, self.previous), selected)

    def test_cancelled_unposted_claim_releases_selection(self):
        self.previous[0]['state'] = 'cancelled'
        self.assertEqual(plan_defect_claim(self.scopes, self.selection, self.previous), self.selection)

    def test_posted_document_cannot_be_cancelled_to_reuse_quantity(self):
        self.previous[0].update(state='cancelled', stock_document_id=90)
        with self.assertRaisesRegex(ValueError, 'cancelled_posted_claim'):
            plan_defect_claim(self.scopes, self.selection, self.previous)

    def test_unidentified_lot_quantity_cannot_be_overallocated(self):
        self.scopes[0].update(unit_stock_proven=False, held_unit_ids=[])
        self.selection[0].update(quantity=2, unit_ids=[])
        with self.assertRaisesRegex(ValueError, 'quantity_already_claimed'):
            plan_defect_claim(self.scopes, self.selection, self.previous)

    def test_foreign_source_rejected(self):
        self.selection[0]['source_line_id'] = 11
        with self.assertRaisesRegex(ValueError, 'foreign_source'):
            plan_defect_claim(self.scopes, self.selection)

    def test_bad_quantity_types_and_fractions_rejected(self):
        for value in [True, False, 0, -1, 0.5, float('nan'), float('inf'), '1']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                plan_defect_claim(self.scopes, [dict(self.selection[0], quantity=value)])

    def test_duplicate_scope_or_selection_rejected(self):
        with self.assertRaises(ValueError):
            plan_defect_claim(self.scopes * 2, self.selection)
        with self.assertRaises(ValueError):
            plan_defect_claim(self.scopes, self.selection * 2)

    def test_serial_scope_requires_one_proven_piece(self):
        self.scopes[0]['tracking'] = 'serial'
        with self.assertRaisesRegex(ValueError, 'unproven_serial_scope'):
            plan_defect_claim(self.scopes, self.selection)

    def test_one_bad_unit_cannot_have_two_possible_sources(self):
        self.scopes.append(dict(self.scopes[0], id=11))
        with self.assertRaisesRegex(ValueError, 'ambiguous_bad_unit_source'):
            plan_defect_claim(self.scopes, self.selection)

    def test_completed_claim_requires_actual_document(self):
        self.previous[0]['state'] = 'done'
        with self.assertRaisesRegex(ValueError, 'invalid_id'):
            plan_defect_claim(self.scopes, [dict(self.selection[0], unit_ids=[105])], self.previous)

    def test_completed_claim_still_occupies_its_piece(self):
        self.previous[0].update(state='done', stock_document_id=90)
        with self.assertRaisesRegex(ValueError, 'already_claimed'):
            plan_defect_claim(self.scopes, self.selection, self.previous)

    def test_partial_recovery_uses_exact_lot_not_native_first_lines(self):
        self.assertEqual(self.recover(), {'finished_unit_ids': [104, 105],
            'components': [dict(raw_line_id=21, quantity=2, unit_ids=[])]})

    def test_two_partial_recoveries_do_not_repeat_lot_A(self):
        previous = self.recover(selected=(102, 103))
        result = self.recover(recovered=[previous])
        self.assertEqual(previous['components'], result['components'])
        self.assertEqual(result['components'][0]['raw_line_id'], 21)

    def test_repeated_finished_identity_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'already_recovered'):
            self.recover(recovered=[self.recover()])

    def test_prior_native_wrong_lot_recovery_is_not_accepted_as_proof(self):
        old = self.recover(selected=(102, 103))
        old['components'] = [dict(raw_line_id=20, quantity=1, unit_ids=[]),
                             dict(raw_line_id=21, quantity=1, unit_ids=[])]
        with self.assertRaisesRegex(ValueError, 'unproven_previous_recovery'):
            self.recover(recovered=[old])

    def test_missing_composition_is_not_filled_by_ratio(self):
        self.compositions.pop()
        with self.assertRaisesRegex(ValueError, 'incomplete_or_excess_composition'):
            self.recover()

    def test_excess_composition_rejected(self):
        self.compositions[4]['components'][0]['quantity'] = 2
        with self.assertRaisesRegex(ValueError, 'incomplete_or_excess_composition'):
            self.recover()

    def test_foreign_mo_or_company_rejected(self):
        for field in ['production_id', 'company_id']:
            changed = deepcopy(self.compositions)
            changed[0][field] = 99
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'foreign_child'):
                plan_component_recovery(self.raw, changed, [104])

    def test_pending_consumption_not_proof(self):
        self.raw[1]['state'] = 'assigned'
        with self.assertRaisesRegex(ValueError, 'unproven_raw_line'):
            self.recover()

    def test_component_native_uom_is_not_finished_piece_count(self):
        for raw in self.raw:
            raw['quantity'] *= 0.5
            raw['uom_id'] = 9
        for child in self.compositions:
            child['components'][0]['quantity'] = 0.5
        self.assertEqual(self.recover()['components'], [dict(raw_line_id=21, quantity=1, unit_ids=[])])

    def test_identified_components_keep_exact_physical_ids(self):
        self.raw[0].update(unit_ids=[201], unit_quantity=1)
        self.raw[1].update(unit_ids=[202, 203, 204, 205], unit_quantity=1)
        for i, child in enumerate(self.compositions, 1):
            child['components'][0]['unit_ids'] = [200+i]
        self.assertEqual(self.recover()['components'], [dict(raw_line_id=21, quantity=2, unit_ids=[204, 205])])

    def test_component_identity_cannot_belong_to_two_children(self):
        self.raw[1].update(unit_ids=[202, 203, 204, 205], unit_quantity=1)
        for i, child in enumerate(self.compositions[1:], 2):
            child['components'][0]['unit_ids'] = [200+i]
        self.compositions[4]['components'][0]['unit_ids'] = [204]
        with self.assertRaisesRegex(ValueError, 'shared_component_identity'):
            self.recover()

    def test_native_serial_component_cannot_be_split_between_children(self):
        self.raw[0].update(tracking='serial', unit_quantity=1)
        self.compositions[0]['components'][0]['quantity'] = 0.5
        self.compositions[1]['components'].append(dict(raw_line_id=20, quantity=0.5))
        with self.assertRaisesRegex(ValueError, 'split_serial_component'):
            self.recover()

    def test_serial_native_uom_conversion_is_preserved(self):
        self.raw[0].update(tracking='serial', quantity=0.5, unit_quantity=0.5, uom_id=9)
        self.compositions[0]['components'][0]['quantity'] = 0.5
        self.assertEqual(self.recover(selected=(101,))['components'],
                         [dict(raw_line_id=20, quantity=0.5, unit_ids=[])])

    def test_full_recovery_preserves_separate_actual_lots(self):
        result = self.recover(selected=(101, 102, 103, 104, 105))
        self.assertEqual(result['components'], [dict(raw_line_id=20, quantity=1, unit_ids=[]),
                                               dict(raw_line_id=21, quantity=4, unit_ids=[])])

    def test_unknown_finished_identity_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'foreign_or_missing_finished_identity'):
            self.recover(selected=(999,))


if __name__ == '__main__':
    unittest.main()
