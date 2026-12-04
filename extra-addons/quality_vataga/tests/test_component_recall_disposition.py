"""Real recall -> native release + existing A decisions, no fake receipts."""
from uuid import uuid4

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from . import test_component_recall as recall_fixture


@tagged('post_install', '-at_install', 'component_recall_disposition')
class TestRecallDisposition(recall_fixture.TestComponentRecall):
    def _finish_component(self, root, good):
        checks = root._component_checks()
        for check in checks:
            check.get_measurement_matrix_data()
            for index, sample in enumerate(check.sample_ids.sorted('sample_number')):
                check.update_measurement_visual_result(sample.id, 'yes' if index < good else 'no')
            (check.do_pass if good == len(check.sample_ids) else check.do_fail)()

    def test_partial_native_release_and_existing_bad_scrap_preserve_original(self):
        alert, raw, receipt, product, lot, warehouse, quarantine, reservation = self._case(reserved=1)
        root = self._isolate(alert)
        self._finish_component(root, 3)
        original = alert.check_id
        root.action_process_component_results()
        hold = root.component_bad_hold_ids.with_user(self.inspector)
        self.assertEqual((hold.received_qty, hold.bad_qty), (1, 1))
        self.assertFalse(hold.receipt_line_id)
        self.assertFalse(hold.receipt_id)
        self.assertFalse(hold.component_receipt_line_id)  # same lot alone is not provenance
        self.assertEqual(self._quant(product, warehouse.lot_stock_id, lot).quantity, 4)
        self.assertEqual(self._quant(product, warehouse.lot_stock_id, lot).reserved_quantity, 1)
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 1)
        with self.assertRaises(UserError):
            hold._claim_incoming_quantity('return', 'bad', 1, 'Unproven source', uuid4().hex)
        claim = hold._claim_incoming_quantity('scrap', 'bad', 1, 'Confirmed residual', uuid4().hex)
        claim.action_execute()
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 0)
        self.assertEqual(original.quality_state, 'fail')
        self.assertEqual(raw.quantity, 2)
        self.assertEqual(reservation.quantity, 1)
        self.assertEqual(receipt.quantity, 7)
        root.action_process_component_results()
        self.assertEqual(len(root.component_bad_hold_ids), 1)
        self.assertEqual(len(hold.operation_ids), 1)
        self.assertEqual(hold.operation_ids.move_id.move_line_ids.lot_id, lot)

    def test_all_fail_proven_supplier_return_and_no_new_receipt(self):
        alert, raw, receipt, product, lot, warehouse, quarantine, _reservation = self._case(linked_receipt=True)
        root = self._isolate(alert)
        self._finish_component(root, 0)
        receipt_count = self.env['stock.picking'].search_count([('picking_type_id.code', '=', 'incoming')])
        root.action_process_component_results()
        hold = root.component_bad_hold_ids.with_user(self.inspector)
        self.assertEqual(hold.component_receipt_line_id, receipt)
        self.assertFalse(root.quality_component_release_ids)
        returned = hold._claim_incoming_quantity('return', 'bad', 5, 'Proven real supplier receipt', uuid4().hex)
        returned.action_execute()
        self.assertEqual(returned.operation_id.move_id.origin_returned_move_id, receipt.move_id)
        self.assertEqual(returned.operation_id.move_id.move_line_ids.location_id, quarantine)
        self.assertEqual(hold.returned_qty, 5)
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 0)
        self.assertEqual(receipt_count, self.env['stock.picking'].search_count([('picking_type_id.code', '=', 'incoming')]))
        self.assertEqual(raw.quantity, 2)

    def test_pending_and_ambiguous_multiple_qcp_fail_closed(self):
        alert, _raw, _receipt, product, lot, _warehouse, quarantine, _reservation = self._case(second_point=True)
        root = self._isolate(alert)
        with self.assertRaises(UserError):
            root.action_process_component_results()
        self._finish_component(root, 3)
        with self.assertRaises(UserError):
            root.action_process_component_results()
        self.assertFalse(root.component_bad_hold_ids)
        self.assertFalse(root.quality_component_release_ids)
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 5)

    def test_all_fail_multiple_qcp_is_safe_without_ordinal_join(self):
        alert, _raw, _receipt, _product, _lot, _warehouse, _quarantine, _reservation = self._case(second_point=True)
        root = self._isolate(alert)
        self._finish_component(root, 0)
        root.action_process_component_results()
        self.assertEqual(root.component_bad_hold_ids.received_qty, 5)

    def test_recall_repair_fresh_internal_qc_partial_pass_and_new_claim(self):
        alert, _raw, _receipt, product, lot, warehouse, quarantine, _reservation = self._case()
        root = self._isolate(alert)
        self._finish_component(root, 0)
        root.action_process_component_results()
        hold = root.component_bad_hold_ids.with_user(self.inspector)
        repair_claim = hold._claim_incoming_quantity('repair', 'bad', 2, 'Rework2 actual held pieces', uuid4().hex)
        repair_claim.action_execute()
        repair = repair_claim.repair_id
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_end()
        for index, check in enumerate(repair_claim.repair_check_ids):
            check.update_measurement_visual_result(check.sample_ids.id, 'yes' if index == 0 else 'no')
            (check.do_pass if index == 0 else check.do_fail)()
        repair_claim.action_execute()
        self.assertEqual((hold.released_qty, hold.remaining_qty), (1, 4))
        self.assertEqual(self._quant(product, warehouse.lot_stock_id, lot).quantity, 1)
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 4)
        self.assertEqual(root.quality_state, 'fail')
        self.assertEqual(alert.check_id.quality_state, 'fail')
        manual = hold._claim_incoming_quantity('other', 'bad', 4, 'Manual quarantine handling only', uuid4().hex)
        self.assertEqual(manual.state, 'confirmed')
        with self.assertRaises(UserError):
            hold._claim_incoming_quantity('scrap', 'bad', 1, 'Cannot overlap manual4', uuid4().hex)

    def test_no_forged_component_result_default_or_hold_source(self):
        alert, _raw, receipt, product, lot, warehouse, quarantine, _reservation = self._case()
        root = self._isolate(alert)
        with self.assertRaises(AccessError):
            root.write({'component_outcome': {'bad': {'1': 5}}})
        with self.assertRaises(AccessError):
            self.env['quality.incoming.hold'].create({'component_root_id': root.id})
        self._finish_component(root, 0)
        root.action_process_component_results()
        hold = root.component_bad_hold_ids.with_user(self.inspector)
        with self.assertRaises(AccessError):
            hold.write({'component_receipt_line_id': receipt.id})
        with self.assertRaises(AccessError):
            root.with_user(self.outsider).action_process_component_results()

    def test_identified_components_keep_bad_ids_through_scrap_and_repair(self):
        parent, checks, _q, _stock = self._unit_order(second_check=True, quantity=7)
        checks.point_id.write({'visual_sample_control_required': True, 'x_control_stage': 'in_process'})
        checks[0].action_prepare_unit_labels()
        units = parent.quality_unit_ids.sorted('suffix')
        for check in checks:
            self._unit_scan(check, units)
            check.do_pass()
        alert, raw, _receipt, product, lot, warehouse, quarantine, _reservation = self._case(input_units=units)
        root = self._isolate(alert)
        for index, check in enumerate(root._assignment_checks()):
            check = check.with_user(self.inspector)
            check.get_measurement_matrix_data()
            self._unit_scan(check, units[2:].sorted('suffix', reverse=bool(index)), failed=units[-2:].ids if index == 0 else ())
            (check.do_fail if index == 0 else check.do_pass)()
        root.action_process_component_results()
        holds = root.component_bad_hold_ids.with_user(self.inspector)
        self.assertEqual(holds.component_unit_id, units[-2:])
        self.assertEqual(holds.mapped('received_qty'), [1, 1])
        scrap_hold = holds.filtered(lambda hold: hold.component_unit_id == units[-1])
        scrap = scrap_hold._claim_incoming_quantity('scrap', 'bad', 1, 'Actual identified bad piece', uuid4().hex)
        scrap.action_execute()
        self.assertEqual(units[-1].state, 'scrapped')
        self.assertEqual(scrap.operation_id.move_id.move_line_ids.quality_unit_ids, units[-1])
        repair_hold = holds - scrap_hold
        claim = repair_hold._claim_incoming_quantity('repair', 'bad', 1, 'Actual rework of second bad ID', uuid4().hex)
        claim.action_execute()
        repair = claim.repair_id
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_end()
        self.assertEqual(repair.move_id.move_line_ids.quality_unit_ids, units[-2])
        for check in claim.repair_check_ids:
            check.update_measurement_visual_result(check.sample_ids.id, 'yes')
            check.do_pass()
        claim.action_execute()
        self.assertEqual(claim.operation_id.move_id.move_line_ids.quality_unit_ids, units[-2])
        self.assertEqual(units[-2]._current_stock_line().location_dest_id, warehouse.lot_stock_id)
        self.assertEqual(self._quant(product, warehouse.lot_stock_id, lot).quantity, 4)
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 0)
        self.assertEqual(raw.move_line_ids.quality_unit_ids, units[:2])
        self.assertEqual(len(parent.quality_unit_ids), 7)
        self.assertEqual(alert.check_id.quality_state, 'fail')

    def test_mixed_existing_decisions_unanimous_deviation_and_material_balance(self):
        alert, raw, receipt, product, lot, warehouse, quarantine, _reservation = self._case(linked_receipt=True)
        root = self._isolate(alert)
        self._finish_component(root, 0)
        root.action_process_component_results()
        hold = root.component_bad_hold_ids.with_user(self.inspector)
        category = self.env['approval.category'].create({'name': 'Component deviation actual two mandatory roles',
            'company_id': self.env.company.id, 'approval_minimum': 2, 'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True, 'quality_incoming_role': role})
                             for user, role in ((self.first, 'constructor'), (self.second, 'gqar'))]})
        hold.required_point_ids.with_env(self.env).incoming_deviation_category_id = category
        claims = {kind: hold._claim_incoming_quantity(kind, 'bad', 1, 'Actual separate '+kind, uuid4().hex)
                  for kind in ('return', 'scrap', 'deviation', 'repair', 'other')}
        self.assertEqual(hold._available_incoming_quantity('bad'), 0)
        claims['return'].action_execute()
        claims['scrap'].action_execute()
        deviation = claims['deviation']
        deviation.action_send_deviation()
        deviation.deviation_request_id.with_user(self.first).action_approve()
        with self.assertRaises(UserError):
            deviation.action_execute()
        deviation.deviation_request_id.with_user(self.second).action_approve()
        deviation.action_execute()
        repair_claim = claims['repair']
        repair_claim.action_execute()
        repair = repair_claim.repair_id
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_end()
        for check in repair_claim.repair_check_ids:
            check.update_measurement_visual_result(check.sample_ids.id, 'yes')
            check.do_pass()
        repair_claim.action_execute()
        self.assertEqual((hold.received_qty, hold.released_qty, hold.returned_qty, hold.scrapped_qty, hold.remaining_qty), (5, 2, 1, 1, 1))
        self.assertEqual((self._quant(product, warehouse.lot_stock_id, lot).quantity,
                          self._quant(product, quarantine, lot).quantity), (2, 1))
        self.assertEqual(claims['other'].state, 'confirmed')
        self.assertEqual((raw.quantity, receipt.quantity), (2, 7))
        self.assertEqual(alert.check_id.quality_state, 'fail')

    def test_partial_package_requires_explicit_unpacking_without_stock_change(self):
        package = self.env['stock.quant.package'].create({'name': 'Actual unopened suspect package'})
        alert, _raw, _receipt, product, lot, warehouse, quarantine, _reservation = self._case(package=package)
        root = self._isolate(alert)
        self._finish_component(root, 3)
        with self.assertRaises(UserError):
            root.action_process_component_results()
        self.assertFalse(root.component_bad_hold_ids)
        self.assertFalse(root.quality_component_release_ids)
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 5)

    def test_new_unidentified_quarantine_stock_after_handoff_cannot_substitute_bad(self):
        alert, _raw, _receipt, product, lot, warehouse, quarantine, _reservation = self._case()
        root = self._isolate(alert)
        self._finish_component(root, 0)
        root.action_process_component_results()
        hold = root.component_bad_hold_ids.with_user(self.inspector)
        self._receipt(warehouse, product, lot, quantity=1, destination=quarantine)
        with self.assertRaises(UserError):
            hold._claim_incoming_quantity('scrap', 'bad', 1, 'Foreign Q cannot be substituted', uuid4().hex)
        self.assertEqual(hold.remaining_qty, 5)
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 6)
        self.assertFalse(hold.operation_ids)


