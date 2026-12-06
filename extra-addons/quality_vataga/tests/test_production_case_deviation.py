"""Exact C deviation with native movements and all mandatory MRB votes."""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from . import test_quality_check_measurement_matrix as unit_fixture
from . import test_production_case_repair as repair_fixture


@tagged('post_install', '-at_install', 'c_identity_deviation')
class TestProductionCaseDeviation(TransactionCase):
    _unit_mrb_case = unit_fixture.TestQualityCheckMeasurementMatrix._unit_mrb_case
    _unit_order = unit_fixture.TestQualityCheckMeasurementMatrix._unit_order
    _unit_scan = unit_fixture.TestQualityCheckMeasurementMatrix._unit_scan
    _stage_c_user = unit_fixture.TestQualityCheckMeasurementMatrix._stage_c_user
    _stage_c_root_cause = unit_fixture.TestQualityCheckMeasurementMatrix._stage_c_root_cause
    _create_quarantine_order = unit_fixture.TestQualityCheckMeasurementMatrix._create_quarantine_order
    _create_check_for_point = unit_fixture.TestQualityCheckMeasurementMatrix._create_check_for_point
    _quantities = repair_fixture.TestProductionCaseRepair._quantities
    _repair_case = repair_fixture.TestProductionCaseRepair._repair_case
    _repairs = repair_fixture.TestProductionCaseRepair._repairs
    _finish = repair_fixture.TestProductionCaseRepair._finish
    _inspect = repair_fixture.TestProductionCaseRepair._inspect

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id = [Command.link(cls.env.ref(name).id) for name in (
            'quality.group_quality_manager', 'stock.group_stock_manager', 'mrp.group_mrp_user')]
        cls.quality_team = cls.env['quality.alert.team'].create({'name': 'AQC-C-TEST deviation C'})

    def _approved(self, values):
        alert, board, second, master = values[5:9]
        alert.with_user(master).action_send_for_board_approval()
        request = alert.quality_mrb_request_id
        request.with_user(board).action_approve()
        request.with_user(second).action_approve()
        return request

    def test_c_deviation_exact_bad_two_native_details_FAIL_preserved_repeat(self):
        values = self._unit_mrb_case('accept_as_is')
        production, checks, units, quarantine, stock, alert, board, second, master = values
        initial = production.quality_disposition_ids.release_move_ids
        with self.assertRaises(UserError), self.env.cr.savepoint():
            alert.with_user(master).action_confirm_ordinary_production()
        alert.with_user(master).action_send_for_board_approval()
        request = alert.quality_mrb_request_id
        frozen = request.quality_mrb_snapshot
        self.assertIn(units[3].name, request.reason)
        self.assertIn(units[4].name, request.reason)
        request.with_user(board).action_approve()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            alert.action_execute_board_quarantine()
        self._quantities(values, 3, 2)
        request.with_user(second).action_approve()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            alert.with_user(second).action_execute_board_quarantine()
        alert.action_execute_board_quarantine()
        picking = alert.board_transfer_id
        self.assertEqual(picking.state, 'done')
        self.assertEqual(picking.move_line_ids, picking.move_ids.move_line_ids)
        self.assertEqual(picking.move_line_ids.quality_unit_ids, units[3:])
        self.assertEqual(picking.move_line_ids.lot_id, production.lot_producing_id)
        self.assertEqual(picking.location_id, quarantine)
        self.assertEqual(picking.location_dest_id, stock)
        self.assertEqual(sum(picking.move_line_ids.mapped('quantity')), 2)
        self.assertEqual(set(picking.move_line_ids.mapped('quantity')), {1})
        self.assertTrue(all(picking.move_ids.mapped('quality_board_accepted')))
        self.assertFalse(picking.move_ids.quality_held_move_id)
        self.assertEqual(production.quality_disposition_ids.release_move_ids, initial)
        self.assertEqual(set(checks.mapped('quality_state')), {'fail'})
        disposition = alert.production_disposition_id
        self.assertEqual((disposition.released_qty, disposition.accepted_deviation_qty,
            disposition.disposed_qty, disposition.remaining_qty), (5, 2, 0, 0))
        self.assertEqual((disposition.good_qty, disposition.bad_qty), (3, 2))
        self.assertEqual(alert.production_case_status, 'deviation')
        self._quantities(values, 5, 0)
        alert.action_execute_board_quarantine()
        self.assertEqual(alert.board_transfer_id, picking)
        self.assertEqual(request.quality_mrb_snapshot, frozen)
        self.assertEqual(units[3:].current_line_id, picking.move_line_ids)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            alert.write({'decision_type': 'repair'})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            picking.move_line_ids[0].write({'location_dest_id': quarantine.id})

    def test_c_deviation_refusal_rework_new_version_no_inherited_votes(self):
        values = self._unit_mrb_case('accept_as_is')
        alert, board, second, master = values[5:9]
        alert.with_user(master).action_send_for_board_approval()
        old = alert.quality_mrb_request_id
        old.with_user(board).action_approve()
        action = old.with_user(second).action_refuse()
        wizard = self.env[action['res_model']].with_user(second).with_context(action['context']).create({
            'reason': 'AQC-C-TEST reject exact deviation, keep isolated'})
        wizard.action_confirm()
        self.assertTrue(old.quality_mrb_invalidated_at)
        self._quantities(values, 3, 2)
        self.assertFalse(alert.production_current_decision_id)
        alert.write({'decision_reason': 'Revised reason requires all fresh votes'})
        new = self._approved(values)
        self.assertNotEqual(old, new)
        self.assertEqual(new.quality_mrb_revision, 2)
        self.assertEqual(old.approver_ids.filtered(lambda row: row.user_id == board).status, 'approved')
        alert.action_execute_board_quarantine()
        self._quantities(values, 5, 0)

    def test_c_deviation_policy_or_reason_changed_requires_new_consensus(self):
        values = self._unit_mrb_case('accept_as_is')
        alert = values[5]
        request = self._approved(values)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            alert.write({'decision_reason': 'Changed after voting'})
        request.category_id.write({'name': 'Harmless label change'})
        request.category_id.approver_ids[0].write({'required': False})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            alert.action_execute_board_quarantine()
        self._quantities(values, 3, 2)
        self.assertFalse(alert.board_transfer_id)

    def test_c_deviation_reserved_residual_cannot_be_released(self):
        values = self._unit_mrb_case('accept_as_is')
        alert = values[5]
        self._approved(values)
        from ..models.production_residual_stock import case_context
        move = self.env['stock.move'].with_context(case_context(self.env)).create({
            'name': 'AQC-C-TEST external reservation', 'product_id': values[0].product_id.id,
            'company_id': values[0].company_id.id,
            'product_uom': values[0].product_uom_id.id, 'product_uom_qty': 1,
            'location_id': values[3].id, 'location_dest_id': values[4].id})
        move._action_confirm(merge=False)
        self.env['stock.move.line'].with_context(case_context(self.env)).create({
            'move_id': move.id, 'product_id': move.product_id.id, 'product_uom_id': move.product_uom.id,
            'quantity': 1, 'lot_id': values[0].lot_producing_id.id,
            'location_id': values[3].id, 'location_dest_id': values[4].id})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            alert.action_execute_board_quarantine()
        self.assertFalse(alert.board_transfer_id)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(values[0].product_id,
            values[3], lot_id=values[0].lot_producing_id), 1)

    def test_c_deviation_private_methods_context_and_audit_cannot_be_forged(self):
        values = self._unit_mrb_case('accept_as_is')
        alert = values[5]
        with self.assertRaises(UserError), self.env.cr.savepoint():
            alert.with_context(quality_vataga_c_deviation=True).action_execute_board_quarantine()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['quality.production.residual.operation'].create({'alert_id': alert.id})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            alert.with_user(values[8]).action_confirm_ordinary_production()
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertFalse(alert.production_c_repair_ids)
        self._quantities(values, 3, 2)

    def test_c_deviation_after_repair_FAIL_preserves_recursive_balance(self):
        values = self._repair_case()
        repair = self._repairs(values)[0]
        root = self._finish(repair, values[9])
        self._inspect(root, values[6], failed=True)
        alert = root.quality_assignment_alert_id.with_user(values[6])
        alert.write({'production_master_id': values[8].id, 'production_executor_id': values[9].id,
            'production_assignment_reason': 'AQC-C-TEST revised C after real repair FAIL',
            'approval_user_id': values[6].id, 'decision_type': 'accept_as_is',
            'decision_reason': 'Accept only one repaired FAIL ID', 'reason_id': self._stage_c_root_cause().id})
        new_values = (*values[:5], alert, *values[6:])
        self._approved(new_values)
        alert.action_execute_board_quarantine()
        self.assertEqual(alert.board_transfer_id.move_line_ids.quality_unit_ids, repair.quality_c_unit_id)
        self.assertEqual(set(root._assignment_checks().mapped('quality_state')), {'fail'})
        self._quantities(values, 4, 1)
        self.assertEqual(values[5].production_disposition_id.released_qty, 4)
        self.assertEqual(values[5].production_disposition_id.remaining_qty, 1)
        self.assertEqual(values[5].production_disposition_id.accepted_deviation_qty, 1)

    def test_c_deviation_full_FAIL_and_native_serial_no_new_identity(self):
        template = self._unit_mrb_case()
        board, second, master = template[6:9]
        for quantity, tracking in ((3, 'lot'), (1, 'serial')):
            production, checks, quarantine, stock = self._unit_order(
                quantity=quantity, tracking=tracking, second_check=True)
            checks.team_id.write({'quality_mrb_category_id': template[5].team_id.quality_mrb_category_id.id})
            checks[0].action_prepare_unit_labels()
            units = production.quality_unit_ids
            for check in checks:
                self._unit_scan(check, units, failed=units.ids)
                check.do_fail()
            alert = production.quality_production_case_ids.with_user(board)
            alert.write({'production_master_id': master.id, 'production_executor_id': board.id,
                'production_assignment_reason': 'AQC-C-TEST exact full FAIL/same serial',
                'approval_user_id': board.id, 'decision_type': 'accept_as_is',
                'decision_reason': 'Accept explicitly proven full FAIL', 'reason_id': self._stage_c_root_cause().id})
            values = (production, checks, units, quarantine, stock, alert, board, second, master)
            self._approved(values)
            alert.action_execute_board_quarantine()
            self._quantities(values, quantity, 0)
            self.assertEqual(alert.board_transfer_id.move_line_ids.quality_unit_ids, units)
            self.assertEqual(alert.board_transfer_id.move_line_ids.lot_id, production.lot_producing_id)
            self.assertEqual(production.quality_unit_ids, units)
            self.assertEqual(set(checks.mapped('quality_state')), {'fail'})
            self.assertEqual(alert.production_disposition_id.accepted_deviation_qty, quantity)

    def test_c_deviation_cannot_reuse_scope_already_given_to_repair(self):
        values = self._repair_case()
        repairs = self._repairs(values)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            values[5].write({'decision_type': 'accept_as_is'})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            values[5].with_user(values[8]).action_send_for_board_approval()
        self.assertFalse(values[5].board_transfer_id)
        self.assertEqual(len(repairs), 2)
        self._quantities(values, 3, 2)

    def test_c_deviation_ignores_caller_native_document_defaults(self):
        values = self._unit_mrb_case('accept_as_is')
        alert = values[5]
        self._approved(values)
        alert.with_context(default_production_id=values[0].id,
            default_raw_material_production_id=values[0].id,
            default_quality_held_move_id=values[0].move_finished_ids[:1].id,
            default_move_line_ids=[Command.clear()], default_lot_id=False).action_execute_board_quarantine()
        moves = alert.board_transfer_id.move_ids
        self.assertFalse(moves.production_id | moves.raw_material_production_id)
        self.assertFalse(moves.quality_held_move_id)
        self.assertEqual(moves.move_line_ids.quality_unit_ids, values[2][3:])
        self._quantities(values, 5, 0)
