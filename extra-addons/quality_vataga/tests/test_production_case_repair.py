"""Native Stock/MRP/Repair evidence; no A authority for identified C units."""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from . import test_quality_check_measurement_matrix as unit_fixture
from ..models.production_residual_stock import case_context


@tagged('post_install', '-at_install', 'c_identity_repair')
class TestProductionCaseRepair(TransactionCase):
    # Reuse fixtures without rerunning every unrelated inherited test a second time.
    _unit_mrb_case = unit_fixture.TestQualityCheckMeasurementMatrix._unit_mrb_case
    _unit_order = unit_fixture.TestQualityCheckMeasurementMatrix._unit_order
    _unit_scan = unit_fixture.TestQualityCheckMeasurementMatrix._unit_scan
    _stage_c_user = unit_fixture.TestQualityCheckMeasurementMatrix._stage_c_user
    _stage_c_root_cause = unit_fixture.TestQualityCheckMeasurementMatrix._stage_c_root_cause
    _create_quarantine_order = unit_fixture.TestQualityCheckMeasurementMatrix._create_quarantine_order
    _create_check_for_point = unit_fixture.TestQualityCheckMeasurementMatrix._create_check_for_point

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id = [Command.link(cls.env.ref(name).id) for name in (
            'quality.group_quality_manager', 'stock.group_stock_manager', 'mrp.group_mrp_user')]
        cls.quality_team = cls.env['quality.alert.team'].create({'name': 'AQC-C-TEST repair C'})
    def _repair_case(self):
        values = self._unit_mrb_case('repair')
        production, checks, units, quarantine, stock, alert, board, second, master = values
        checks.point_id.write({'visual_sample_control_required': True})
        executor = self._stage_c_user('repair-executor-%s' % production.id,
            ['quality_vataga.group_quality_production_executor', 'stock.group_stock_user'])
        alert.write({'production_executor_id': executor.id, 'user_id': board.id})
        self.assertTrue(board.has_group('quality.group_quality_user'))
        self.assertTrue(board.active and not board.share)
        self.assertEqual(set(checks.point_id.test_type_id.mapped('technical_name')), {'passfail'})
        self.assertTrue(all(checks.point_id.mapped('visual_sample_control_required')))
        return (*values, executor)

    def _repairs(self, values):
        alert, master, executor = values[5], values[8], values[9]
        alert.with_user(master).action_confirm_ordinary_production()
        alert.with_user(executor).action_execute_ordinary_production()
        return alert.production_c_repair_ids.sorted('id')

    def _finish(self, repair, executor):
        repair = repair.with_user(executor)
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_done()
        return repair.quality_c_check_id

    def _inspect(self, root, inspector, *, failed=False, complete=True):
        checks = root._assignment_checks().with_user(inspector).sorted('id')
        for check in checks if complete else checks[:1]:
            self._unit_scan(check, root.quality_assignment_unit_ids,
                            failed=root.quality_assignment_unit_ids.ids if failed else ())
            check.do_fail() if failed else check.do_pass()
        return checks

    def _quantities(self, values, stock_quantity, quarantine_quantity):
        production, _checks, _units, quarantine, stock = values[:5]
        quant = self.env['stock.quant']
        self.assertEqual(quant._get_available_quantity(production.product_id, stock,
            lot_id=production.lot_producing_id), stock_quantity)
        self.assertEqual(quant._get_available_quantity(production.product_id, quarantine,
            lot_id=production.lot_producing_id), quarantine_quantity)

    def test_c_repair_actual_self_move_pending_all_qcp_and_partial_fail(self):
        values = self._repair_case()
        production, original, units, _q, _s, alert, inspector, _second, master, executor = values
        repairs = self._repairs(values)
        self.assertEqual(len(repairs), 2)
        self.assertEqual(repairs.quality_c_unit_id, units[3:])
        self.assertFalse(repairs.move_id)
        self._quantities(values, 3, 2)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            repairs[0].with_user(master).action_repair_done()
        first = self._finish(repairs[0], executor)
        for action in ('action_validate', 'action_repair_start', 'action_repair_cancel'):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                getattr(repairs[0].with_user(executor), action)()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            repairs[1].with_user(executor).action_repair_cancel()
        self.assertEqual(len(first._assignment_checks()), 2)
        self.assertEqual(first.quality_c_repair_id, repairs[0])
        self._inspect(first, inspector, complete=False)
        self._quantities(values, 3, 2)
        last = first._assignment_checks().sorted('id')[-1].with_user(inspector)
        self._unit_scan(last, first.quality_assignment_unit_ids)
        last.do_pass()
        self._quantities(values, 4, 1)
        release = first.quality_assignment_disposition_id.release_move_ids
        self.assertTrue(release.picking_id)
        self.assertEqual(release.picking_id.move_line_ids, release.move_line_ids)
        self.assertEqual(release.move_line_ids.quality_unit_ids, repairs[0].quality_c_unit_id)
        second_root = self._finish(repairs[1], executor)
        self._inspect(second_root, inspector, failed=True)
        self._quantities(values, 4, 1)
        self.assertEqual(set(original.mapped('quality_state')), {'fail'})
        self.assertEqual(second_root.quality_assignment_alert_id.production_route, 'unclassified')
        self.assertFalse(second_root.quality_assignment_alert_id.production_current_decision_id)
        self.assertEqual(alert.production_disposition_id.released_qty, 4)
        self.assertEqual(alert.production_disposition_id.remaining_qty, 1)
        movement, checks = repairs.move_id, repairs.quality_c_check_id
        repairs.with_user(executor).action_repair_done()
        alert.with_user(executor).action_execute_ordinary_production()
        self.assertEqual(repairs.move_id, movement)
        self.assertEqual(repairs.quality_c_check_id, checks)
        self.assertEqual(production.quality_unit_ids, units)
        for line in repairs.move_id.move_line_ids:
            self.assertEqual(len(line.quality_unit_ids), 1)
            self.assertEqual(line.quantity, 1)
            self.assertEqual(line.location_id, line.location_dest_id)

    def test_c_repair_cancel_unstarted_requires_new_confirmed_decision(self):
        values = self._repair_case()
        repairs = self._repairs(values)
        repairs[0].with_user(values[9]).action_repair_cancel()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            repairs[1].with_user(values[9]).action_validate()
        repairs[1].with_user(values[9]).action_repair_cancel()
        self.assertEqual(set(repairs.mapped('state')), {'cancel'})
        self.assertFalse(repairs.move_id | repairs.move_ids)
        values[5].action_revoke_ordinary_production()
        values[5].with_user(values[8]).action_confirm_ordinary_production()
        values[5].with_user(values[9]).action_execute_ordinary_production()
        self.assertEqual(len(values[5].production_c_repair_ids), 4)
        self._quantities(values, 3, 2)

    def test_c_repair_public_forgery_source_and_state_changes_denied(self):
        values = self._repair_case()
        repair = self._repairs(values)[0]
        for data in ({'state': 'done'}, {'lot_id': False}, {'quality_c_unit_id': values[2][0].id},
                     {'quality_c_point_ids': [Command.clear()]}, {'user_id': values[8].id}):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                repair.write(data)
        for key, value in (('quality_c_decision_id', repair.quality_c_decision_id.id),
                           ('quality_c_unit_id', repair.quality_c_unit_id.id)):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                self.env['repair.order'].with_context(**{'default_' + key: value}).create({
                    'product_id': repair.product_id.id, 'product_qty': 1})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['quality.check'].create({'quality_c_repair_id': repair.id})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.env['quality.alert'].with_context(default_decision_type='repair').create({'name': 'Not a C case'})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['stock.move'].with_context(default_repair_id=repair.id).create({
                'name': 'Forged repair default', 'product_id': repair.product_id.id,
                'product_uom': repair.product_uom.id, 'product_uom_qty': 1,
                'location_id': repair.location_id.id, 'location_dest_id': repair.location_id.id})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            values[5].with_user(values[8]).action_execute_ordinary_production()
        values[8].groups_id = [Command.link(self.env.ref(name).id) for name in (
            'stock.group_stock_user', 'quality_vataga.group_quality_production_executor')]
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            values[5].with_user(values[8]).action_execute_ordinary_production()
        self._quantities(values, 3, 2)

    def test_c_repair_critical_requires_every_existing_mrb_approver(self):
        values = self._repair_case()
        alert, board, second, master = values[5:9]
        alert.with_user(master).action_send_for_board_approval()
        request = alert.quality_mrb_request_id
        request.with_user(board).action_approve()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            alert.action_execute_board_quarantine()
        self.assertFalse(alert.production_c_repair_ids)
        request.with_user(second).action_approve()
        alert.action_execute_board_quarantine()
        repairs = alert.production_c_repair_ids
        self.assertEqual(len(repairs), 2)
        self.assertEqual(repairs.user_id, board)
        first = self._finish(repairs[0], board)
        self._inspect(first, board)
        self._quantities(values, 4, 1)
        alert.action_execute_board_quarantine()
        self.assertEqual(alert.production_c_repair_ids, repairs)

    def test_c_repair_repeat_fail_new_c_decision_same_ID_no_new_receipt(self):
        values = self._repair_case()
        repairs = self._repairs(values)
        root = self._finish(repairs[0], values[9])
        self._inspect(root, values[6], failed=True)
        new_case = root.quality_assignment_alert_id.with_user(values[6])
        new_case.write({'production_master_id': values[8].id, 'production_executor_id': values[9].id,
            'production_assignment_reason': 'Reassign after actual new FAIL', 'user_id': values[6].id,
            'decision_type': 'repair', 'decision_reason': 'Second repair of same proven ID',
            'reason_id': self._stage_c_root_cause().id})
        new_case.with_user(values[8]).action_confirm_ordinary_production()
        new_case.with_user(values[9]).action_execute_ordinary_production()
        second_repair = new_case.production_c_repair_ids
        self.assertEqual(second_repair.quality_c_unit_id, repairs[0].quality_c_unit_id)
        self.assertEqual(second_repair.quality_c_source_line_id, repairs[0].move_id.move_line_ids)
        second_root = self._finish(second_repair, values[9])
        self._inspect(second_root, values[6])
        self._quantities(values, 4, 1)
        self.assertEqual(values[5].production_disposition_id.released_qty, 4)
        self.assertEqual(values[5].production_disposition_id.remaining_qty, 1)
        self.assertEqual(root.quality_assignment_disposition_id.released_qty, 1)
        self.assertEqual(set(root._assignment_checks().mapped('quality_state')), {'fail'})

    def test_c_repair_other_reservation_and_unproven_source_block_before_RO(self):
        values = self._repair_case()
        # The private fixture authorizes creation of a competing native reserve,
        # without posting any movement or changing quants directly.
        other = self.env['stock.move'].with_context(case_context(self.env)).create({
            'name': 'AQC-C-TEST competing quarantine reservation', 'product_id': values[0].product_id.id,
            'company_id': values[0].company_id.id,
            'product_uom': values[0].product_uom_id.id, 'product_uom_qty': 1,
            'location_id': values[3].id, 'location_dest_id': values[4].id})
        other._action_confirm(merge=False)
        self.env['stock.move.line'].with_context(case_context(self.env)).create({
            'move_id': other.id, 'product_id': other.product_id.id, 'product_uom_id': other.product_uom.id,
            'quantity': 1, 'lot_id': values[0].lot_producing_id.id,
            'location_id': values[3].id, 'location_dest_id': values[4].id})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            values[5].with_user(values[8]).action_confirm_ordinary_production()
        self.assertFalse(values[5].production_c_repair_ids)

    def test_c_repair_native_serial_retains_same_ID_and_SN(self):
        production, checks, quarantine, stock = self._unit_order(quantity=1, tracking='serial', second_check=True)
        checks.point_id.write({'visual_sample_control_required': True})
        checks[0].action_prepare_unit_labels()
        unit = production.quality_unit_ids
        for check in checks:
            self._unit_scan(check, unit, failed=unit.ids)
            check.do_fail()
        inspector = self._stage_c_user('serial-repair-inspector-%s' % production.id,
            ['quality.group_quality_manager', 'stock.group_stock_user', 'mrp.group_mrp_user'])
        master = self._stage_c_user('serial-repair-master-%s' % production.id,
            ['quality_vataga.group_quality_production_master'])
        executor = self._stage_c_user('serial-repair-executor-%s' % production.id,
            ['quality_vataga.group_quality_production_executor', 'stock.group_stock_user'])
        case = production.quality_production_case_ids.with_user(inspector)
        case.write({'production_master_id': master.id, 'production_executor_id': executor.id,
            'production_assignment_reason': 'Isolated native serial repair', 'user_id': inspector.id,
            'decision_type': 'repair', 'decision_reason': 'Repair actual serial only',
            'reason_id': self._stage_c_root_cause().id})
        case.with_user(master).action_confirm_ordinary_production()
        case.with_user(executor).action_execute_ordinary_production()
        repair = case.production_c_repair_ids
        self.assertEqual(repair.quality_c_unit_id, unit)
        root = self._finish(repair, executor)
        self._inspect(root, inspector)
        self.assertEqual(repair.move_id.move_line_ids.lot_id, unit.lot_id)
        self.assertEqual(root.quality_assignment_disposition_id.release_move_ids.move_line_ids.quality_unit_ids, unit)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=unit.lot_id), 1)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, quarantine, lot_id=unit.lot_id), 0)
        self.assertEqual(production.quality_unit_ids, unit)
        self.assertEqual(set(checks.mapped('quality_state')), {'fail'})
