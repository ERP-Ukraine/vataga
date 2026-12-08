"""Real receipt/consumption/reservation/isolation/release; no quant writes."""
from uuid import uuid4
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from . import test_quality_check_measurement_matrix as unit_fixture
from ..models.stock_quarantine import QUARANTINE_CONTEXT, QUARANTINE_OPERATION


@tagged('post_install', '-at_install', 'component_recall')
class TestComponentRecall(TransactionCase):
    _unit_order = unit_fixture.TestQualityCheckMeasurementMatrix._unit_order
    _unit_scan = unit_fixture.TestQualityCheckMeasurementMatrix._unit_scan

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= (cls.env.ref('quality.group_quality_manager')
                                   | cls.env.ref('stock.group_stock_manager') | cls.env.ref('mrp.group_mrp_user'))
        cls.quality_team = cls.env['quality.alert.team'].create({'name': 'Component recall fixture'})
        cls.test_type = cls.env['quality.point.test_type'].search([('technical_name', '=', 'passfail')], limit=1)
        if not cls.test_type:
            cls.test_type = cls.env['quality.point.test_type'].create({'name': 'Pass - Fail', 'technical_name': 'passfail'})
        env = cls.env(context=dict(cls.env.context, no_reset_password=True))
        cls.first = new_test_user(env, login='component_board_first', groups=(
            'base.group_user,quality_vataga.group_quality_board_approval,stock.group_stock_user,quality.group_quality_user,mrp.group_mrp_user'))
        cls.second = new_test_user(env, login='component_board_second', groups=(
            'base.group_user,quality_vataga.group_quality_board_approval'))
        cls.outsider = new_test_user(env, login='component_outsider', groups='base.group_user,stock.group_stock_user')
        cls.inspector = new_test_user(env, login='component_inspector', groups=(
            'base.group_user,quality.group_quality_manager,stock.group_stock_user,mrp.group_mrp_user'))
        cls.master = new_test_user(env, login='component_critical_master', groups=(
            'base.group_user,quality_vataga.group_quality_production_master'))
        cls.category = cls.env['approval.category'].create({
            'name': 'Component investigation unanimous MRB', 'company_id': cls.env.company.id,
            'approval_minimum': 2, 'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True}) for user in (cls.first, cls.second)]})
        cls.team = cls.env['quality.alert.team'].create({'name': 'Component MRB', 'quality_mrb_category_id': cls.category.id})

    def _create_check_for_point(self, point, **values):
        return self.env['quality.check'].create({'point_id': point.id, 'team_id': point.team_id.id,
                                               'test_type_id': point.test_type_id.id, **values})

    def _create_quarantine_order(self, case_control=False):
        warehouse = self.env['stock.warehouse'].search([('code', '=', 'CAB'), ('company_id', '=', self.env.company.id)], limit=1)
        if not warehouse:
            warehouse = self.env['stock.warehouse'].create({'name': 'Component CAB', 'code': 'CAB'})
        quarantine = warehouse.manu_type_id.quality_quarantine_location_id
        if not quarantine:
            context = {QUARANTINE_CONTEXT: QUARANTINE_OPERATION}
            quarantine = self.env['stock.location'].with_context(**context).create({
                'name': 'Component test Q', 'usage': 'internal', 'company_id': self.env.company.id,
                'location_id': warehouse.view_location_id.id, 'quality_quarantine': True})
            warehouse.manu_type_id.with_context(**context).write({'quality_quarantine_location_id': quarantine.id})
        product = self.env['product.product'].create({'name': 'Recall assembled part', 'type': 'product', 'tracking': 'lot',
            'quality_partial_production_control': case_control, 'quality_production_case_control': case_control})
        workcenter = self.env['mrp.workcenter'].create({'name': 'Recall assembly operation'})
        bom = self.env['mrp.bom'].create({'product_id': product.id, 'product_tmpl_id': product.product_tmpl_id.id,
            'operation_ids': [Command.create({'name': 'Recall assembly', 'workcenter_id': workcenter.id})]})
        point = self.env['quality.point'].create({'title': 'Recall original assembly QC', 'team_id': self.quality_team.id,
            'company_id': self.env.company.id, 'test_type_id': self.test_type.id, 'x_control_stage': 'in_process',
            'visual_sample_control_required': True, 'product_ids': [Command.set(product.ids)],
            'picking_type_ids': [Command.set(warehouse.manu_type_id.ids)], 'operation_id': bom.operation_ids.id})
        production = self.env['mrp.production'].create({
            'product_id': product.id, 'product_qty': 5,
            'product_uom_id': product.uom_id.id, 'picking_type_id': warehouse.manu_type_id.id, 'bom_id': bom.id})
        production.action_confirm()
        check = production.quality_quarantine_check_ids.filtered(lambda item: item.point_id == point)
        if not check:
            check = self._create_check_for_point(point, production_id=production.id, workorder_id=production.workorder_ids.id,
                                                 product_id=product.id, company_id=self.env.company.id)
        lot = self.env['stock.lot'].create({'name': str(uuid4()), 'product_id': product.id, 'company_id': self.env.company.id})
        production.write({'lot_producing_id': lot.id, 'qty_producing': 5})
        return production, check, quarantine, warehouse.lot_stock_id

    def _receipt(self, warehouse, product, lot, quantity=7, owner=False, package=False, destination=False):
        supplier = self.env.ref('stock.stock_location_suppliers')
        destination = destination or warehouse.lot_stock_id
        env = self.env(context=dict(self.env.context, **{QUARANTINE_CONTEXT: QUARANTINE_OPERATION})) if destination.quality_quarantine else self.env
        picking = env['stock.picking'].create({'picking_type_id': warehouse.in_type_id.id,
            'location_id': supplier.id, 'location_dest_id': destination.id})
        move = env['stock.move'].create({'name': 'Actual component receipt', 'picking_id': picking.id,
            'product_id': product.id, 'product_uom': product.uom_id.id, 'product_uom_qty': quantity,
            'location_id': supplier.id, 'location_dest_id': destination.id})
        picking.action_confirm()
        move.move_line_ids.unlink()
        env['stock.move.line'].create({'move_id': move.id, 'picking_id': picking.id, 'product_id': product.id,
            'product_uom_id': product.uom_id.id, 'quantity': quantity, 'lot_id': lot.id,
            'location_id': supplier.id, 'location_dest_id': destination.id,
            'owner_id': owner.id if owner else False, 'result_package_id': package.id if package else False})
        move.picked = True
        picking._action_done()
        return move.move_line_ids

    def _case(self, reserved=0, input_units=False, second_point=False, protected=False,
              tracking='lot', prepare=True, owner=False, package=False, linked_receipt=False, good=0):
        production, original, quarantine, stock = self._create_quarantine_order(case_control=protected)
        warehouse = production.picking_type_id.warehouse_id
        component = input_units.product_id if input_units else self.env['product.product'].create({
            'name': 'Actual suspect supplier component', 'type': 'product', 'tracking': tracking})
        lot = input_units.lot_id if input_units else self.env['stock.lot'].create({
            'name': 'Same printed name is not identity', 'product_id': component.id, 'company_id': self.env.company.id})
        consumed = 1 if tracking == 'serial' else 2
        received = self.env['stock.move.line'] if input_units else self._receipt(
            warehouse, component, lot, quantity=1 if tracking == 'serial' else 7, owner=owner, package=package)
        bom_line = self.env['mrp.bom.line'].create({'bom_id': production.bom_id.id, 'product_id': component.id,
            'product_qty': consumed / 5, 'product_uom_id': component.uom_id.id})
        raw = self.env['stock.move'].create({'name': 'Actual component consumption', 'product_id': component.id,
            'product_uom': component.uom_id.id, 'product_uom_qty': consumed, 'location_id': stock.id,
            'location_dest_id': production.production_location_id.id, 'company_id': production.company_id.id,
            'raw_material_production_id': production.id, 'bom_line_id': bom_line.id,
            'move_orig_ids': [Command.set(received.move_id.ids)] if linked_receipt else [Command.clear()]})
        raw._action_confirm(merge=False)
        if input_units:
            for unit in input_units[:2]:
                raw.select_physical_unit(unit.code)
        else:
            raw.move_line_ids.unlink()
            self.env['stock.move.line'].create({'move_id': raw.id, 'product_id': component.id,
                'product_uom_id': component.uom_id.id, 'quantity': consumed, 'lot_id': lot.id,
                'owner_id': owner.id if owner else False, 'package_id': package.id if package else False,
                'location_id': stock.id, 'location_dest_id': production.production_location_id.id, 'picked': True})
            raw.picked = True
        production.button_mark_done()
        self.assertEqual(production.state, 'done')
        original.get_measurement_matrix_data()
        for index, sample in enumerate(original.sample_ids.sorted('sample_number')):
            original.update_measurement_visual_result(sample.id, 'yes' if index < good else 'no')
        original.do_fail()
        alert = production.quality_production_case_ids
        if alert:
            alert = alert.with_user(self.inspector)
            alert.write({'team_id': self.team.id, 'approval_user_id': self.first.id,
                         'production_master_id': self.master.id,
                         'production_assignment_reason': 'Isolated component investigation assignments'})
        else:
            alert = self.env['quality.alert'].create({'name': 'Actual component investigation', 'check_id': original.id,
            'product_id': production.product_id.id, 'lot_id': production.lot_producing_id.id,
            'company_id': self.env.company.id, 'team_id': self.team.id, 'approval_user_id': self.first.id,
            'stage_id': self.env.ref('quality_vataga.quality_alert_stage_board_analysis').id})
        if not input_units:
            point = self.env['quality.point'].create({'title': 'Explicit component full inspection',
                'company_id': self.env.company.id, 'team_id': self.quality_team.id, 'test_type_id': self.test_type.id,
                'x_control_stage': 'in_process', 'visual_sample_control_required': True,
                'picking_type_ids': [Command.set(warehouse.int_type_id.ids)], 'product_ids': [Command.set(component.ids)]})
            if second_point:
                point.copy({'title': 'Second mandatory component inspection'})
        reservation = self.env['stock.move']
        if reserved:
            reservation = self.env['stock.move'].create({'name': 'Existing reservation not to remove',
                'product_id': component.id, 'product_uom': component.uom_id.id, 'product_uom_qty': reserved,
                'company_id': self.env.company.id, 'location_id': stock.id,
                'location_dest_id': self.env.ref('stock.stock_location_customers').id})
            reservation._action_confirm(merge=False)
            reservation._action_assign()
        wizard = self.env['quality.component.control'].with_user(self.inspector).create({'alert_id': alert.id,
            'consumption_line_id': raw.move_line_ids[:1].id, 'inspector_id': self.inspector.id,
            'reason': 'Suspect actual consumed component lot; investigate free CAB stock'})
        if prepare:
            wizard.action_prepare()
        return alert, raw, received, component, lot, warehouse, quarantine, reservation

    def _approve(self, alert):
        alert.action_send_for_board_approval()
        request = alert.quality_mrb_request_id
        request.with_user(self.first).action_approve()
        request.with_user(self.second).action_approve()
        return request

    def _isolate(self, alert):
        self._approve(alert)
        alert.with_user(self.first).action_execute_component_control()
        return alert.quality_component_check_ids.filtered('quality_component_request_id').with_user(self.inspector)

    def _quant(self, product, location, lot):
        return self.env['stock.quant'].sudo().search([
            ('product_id', '=', product.id), ('location_id', '=', location.id), ('lot_id', '=', lot.id)])

    def test_native_free_residual_preserves_reservation_consumption_finished_output_and_votes(self):
        alert, raw, received, product, lot, warehouse, quarantine, reservation = self._case(reserved=1)
        original = alert.check_id
        output = original.production_id.move_finished_ids
        self.assertEqual(alert.quality_component_proposal['quantity'], 4)
        self.assertEqual(alert.quality_component_proposal['supplier_receipt_line_ids'], received.ids)
        self.assertFalse(alert.quality_component_check_ids)
        request = self._approve(alert)
        roots_before = self.env['quality.check'].search_count([])
        alert.with_user(self.first).action_execute_component_control()
        root = alert.quality_component_check_ids.filtered('quality_component_root_id')[:1]
        self.assertEqual((self._quant(product, warehouse.lot_stock_id, lot).quantity,
                          self._quant(product, warehouse.lot_stock_id, lot).reserved_quantity), (1, 1))
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 4)
        self.assertEqual(raw.quantity, 2)
        self.assertEqual(raw.state, 'done')
        self.assertEqual(reservation.quantity, 1)
        self.assertEqual(original.quality_state, 'fail')
        self.assertEqual(original.production_id.move_finished_ids, output)
        self.assertTrue(request.quality_mrb_invalidated_at)
        self.assertTrue(all(row.status == 'approved' for row in request.approver_ids))
        self.assertTrue(alert.is_board_analysis_stage)
        self.assertFalse(alert.board_executed_at)
        alert.with_user(self.first).action_execute_component_control()
        self.assertEqual(self.env['quality.check'].search_count([]), roots_before + 1)
        self.assertEqual(root.quality_component_hold_id.state, 'done')

    def test_full_pass_separate_native_release_and_repeated_execution(self):
        alert, raw, _received, product, lot, warehouse, quarantine, _reservation = self._case()
        root = self._isolate(alert)
        with self.assertRaises(UserError), self.cr.savepoint():
            root.action_release_component_control()
        root.get_measurement_matrix_data()
        for sample in root.sample_ids:
            root.update_measurement_visual_result(sample.id, 'yes')
        root.do_pass()
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 5)
        root.action_release_component_control()
        pickings = root.quality_component_release_ids
        self.assertEqual(pickings.state, 'done')
        self.assertEqual(pickings.move_line_ids, pickings.move_ids.move_line_ids)
        self.assertEqual((pickings.move_line_ids.lot_id, pickings.move_line_ids.quantity), (lot, 5))
        self.assertEqual((self._quant(product, warehouse.lot_stock_id, lot).quantity,
                          sum(self._quant(product, quarantine, lot).mapped('quantity'))), (5, 0))
        root.action_release_component_control()
        self.assertEqual(root.quality_component_release_ids, pickings)
        self.assertEqual(raw.quantity, 2)
        self.assertEqual(alert.check_id.quality_state, 'fail')

    def test_native_release_quality_factory_skips_only_managed_duplicate(self):
        """Exercise the EE factory boundary with native Stock's reduced context."""
        alert, _raw, received, _product, _lot, _warehouse, _quarantine, _reservation = self._case()
        root = self._isolate(alert)
        root.get_measurement_matrix_data()
        for sample in root.sample_ids:
            root.update_measurement_visual_result(sample.id, 'yes')
        root.do_pass()
        generated = []
        move_class = type(self.env['stock.move'])
        confirm = move_class._action_confirm

        def native_quality_factory(moves, *args, **kwargs):
            result = confirm(moves, *args, **kwargs)
            for move in moves.filtered(lambda item: item.quality_held_move_id.quality_component_check_id):
                check = move.env['quality.check'].create({
                    'point_id': root.point_id.id, 'product_id': root.product_id.id,
                    'company_id': root.company_id.id, 'team_id': root.team_id.id,
                    'test_type_id': root.test_type_id.id, 'picking_id': move.picking_id.id})
                generated.append(check.ids)
            return result

        with patch.object(move_class, '_action_confirm', native_quality_factory):
            root.action_release_component_control()
        self.assertEqual(generated, [[]])
        self.assertEqual(root.quality_state, 'pass')
        picking = root.quality_component_release_ids
        self.assertEqual(picking.state, 'done')
        # External/default context cannot disable native QC creation, even for
        # an existing release. Only the unforgeable Stock executor may do so.
        ordinary = self.env['quality.check'].with_context({QUARANTINE_CONTEXT: True}).create({
            'point_id': root.point_id.id, 'product_id': root.product_id.id,
            'company_id': root.company_id.id, 'team_id': root.team_id.id,
            'test_type_id': root.test_type_id.id, 'picking_id': picking.id})
        self.assertTrue(ordinary)
        self.assertFalse(ordinary.quality_component_root_id)
        normal_stock = self.env['quality.check'].with_context({QUARANTINE_CONTEXT: QUARANTINE_OPERATION}).create({
            'point_id': root.point_id.id, 'product_id': root.product_id.id,
            'company_id': root.company_id.id, 'team_id': root.team_id.id,
            'test_type_id': root.test_type_id.id, 'picking_id': received.picking_id.id})
        self.assertTrue(normal_stock)
        self.assertFalse(normal_stock.quality_component_root_id)

    def test_pending_second_point_and_mixed_without_physical_ids_hold_all(self):
        alert, _raw, _received, product, lot, warehouse, quarantine, _reservation = self._case(second_point=True)
        root = self._isolate(alert)
        checks = root._component_checks()
        self.assertEqual(len(checks), 2)
        for check in checks:
            check.get_measurement_matrix_data()
            for sample in check.sample_ids:
                check.update_measurement_visual_result(sample.id, 'yes')
        checks[0].do_pass()
        with self.assertRaises(UserError), self.cr.savepoint():
            root.action_release_component_control()
        checks[1].update_measurement_visual_result(checks[1].sample_ids[-1].id, 'no')
        checks[1].do_fail()
        with self.assertRaises(UserError), self.cr.savepoint():
            root.action_release_component_control()
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 5)
        self.assertFalse(root.quality_component_release_ids)

    def test_only_one_vote_and_unassigned_executor_cannot_isolate(self):
        alert, _raw, _received, product, lot, warehouse, quarantine, _reservation = self._case()
        alert.action_send_for_board_approval()
        alert.quality_mrb_request_id.with_user(self.first).action_approve()
        for actor in (self.first, self.second, self.outsider):
            with self.assertRaises(UserError), self.cr.savepoint():
                alert.with_user(actor).action_execute_component_control()
        self.assertEqual(self._quant(product, warehouse.lot_stock_id, lot).quantity, 5)
        self.assertFalse(self._quant(product, quarantine, lot))

    def test_changed_actual_reservation_after_votes_requires_rework(self):
        alert, _raw, _received, product, lot, warehouse, quarantine, _reservation = self._case()
        self._approve(alert)
        move = self.env['stock.move'].create({'name': 'Competing actual reservation', 'product_id': product.id,
            'product_uom': product.uom_id.id, 'product_uom_qty': 1, 'location_id': warehouse.lot_stock_id.id,
            'location_dest_id': self.env.ref('stock.stock_location_customers').id})
        move._action_confirm()
        move._action_assign()
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(self.first).action_execute_component_control()
        self.assertFalse(alert.quality_component_check_ids)
        self.assertEqual(self._quant(product, warehouse.lot_stock_id, lot).reserved_quantity, 1)
        self.assertFalse(self._quant(product, quarantine, lot))

    def test_direct_default_scope_and_qc_link_forgery_rejected(self):
        alert, _raw, _received, _product, _lot, _warehouse, _quarantine, _reservation = self._case()
        with self.assertRaises(AccessError):
            alert.write({'quality_component_proposal': {'quantity': 500}})
        forged = self.env['quality.alert'].with_context(default_quality_component_proposal={'quantity': 500}).create({'name': 'Cannot inherit fake scope'})
        self.assertFalse(forged.quality_component_proposal)
        with self.assertRaises(AccessError):
            self.env['quality.check'].create({'quality_component_alert_id': alert.id})
        root = self._isolate(alert)
        with self.assertRaises(AccessError):
            root.write({'quality_component_root_id': False})
        with self.assertRaises(UserError):
            root.unlink()
        with self.assertRaises(AccessError):
            root.with_user(self.outsider).get_measurement_matrix_data()

    def test_qcp_change_cannot_change_approved_inspection_criteria(self):
        alert, _raw, _received, _product, _lot, _warehouse, _quarantine, _reservation = self._case()
        self._approve(alert)
        self.env['quality.point'].browse(alert.quality_component_proposal['point_ids']).write({'visual_sample_control_required': False})
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(self.first).action_execute_component_control()
        self.assertFalse(alert.quality_component_check_ids)

    def test_all_fail_freezes_samples_and_holds_every_component(self):
        alert, _raw, _received, product, lot, _warehouse, quarantine, _reservation = self._case()
        root = self._isolate(alert)
        root.get_measurement_matrix_data()
        for sample in root.sample_ids:
            root.update_measurement_visual_result(sample.id, 'no')
        root.do_fail()
        with self.assertRaises(UserError):
            root.update_measurement_visual_result(root.sample_ids[0].id, 'yes')
        with self.assertRaises(UserError):
            root.write({'quality_state': 'none'})
        with self.assertRaises(UserError), self.cr.savepoint():
            root.action_release_component_control()
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 5)
        self.assertFalse(root.quality_component_release_ids)

    def test_qc_pass_does_not_grant_inspector_stock_execution_rights(self):
        alert, _raw, _received, product, lot, _warehouse, quarantine, _reservation = self._case()
        root = self._isolate(alert)
        root.get_measurement_matrix_data()
        for sample in root.sample_ids:
            root.update_measurement_visual_result(sample.id, 'yes')
        root.do_pass()
        quality_only = new_test_user(self.env(context=dict(self.env.context, no_reset_password=True)),
            login='component_quality_only', groups='base.group_user,quality.group_quality_user')
        with self.assertRaises(AccessError):
            root.with_user(quality_only).action_release_component_control()
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 5)

    def test_native_wrong_destination_rolls_back_isolation_and_qc(self):
        alert, _raw, _received, product, lot, warehouse, quarantine, _reservation = self._case()
        self._approve(alert)
        klass = type(self.env['stock.picking'])
        native = klass._action_done
        def wrong_destination(pickings):
            result = native(pickings)
            lines = pickings.move_ids.filtered('quality_component_check_id').move_line_ids
            lines.write({'location_dest_id': warehouse.lot_stock_id.id})
            return result
        with patch.object(klass, '_action_done', wrong_destination), self.assertRaises(UserError):
            alert.with_user(self.first).action_execute_component_control()
        self.assertFalse(alert.quality_component_check_ids)
        self.assertEqual(self._quant(product, warehouse.lot_stock_id, lot).quantity, 5)
        self.assertFalse(self._quant(product, quarantine, lot))

    def test_recalled_manufactured_components_reuse_ids_and_multiop_partial_release(self):
        parent, checks, _q, _stock = self._unit_order(second_check=True, quantity=7)
        checks[0].action_prepare_unit_labels()
        units = parent.quality_unit_ids.sorted('suffix')
        for check in checks:
            self._unit_scan(check, units)
            check.do_pass()
        alert, raw, _received, product, lot, warehouse, quarantine, _reservation = self._case(input_units=units)
        root = self._isolate(alert)
        self.assertTrue(root.quality_assignment_root_id)
        self.assertEqual(root.quality_assignment_unit_ids, units[2:])
        self.assertFalse(root.quality_component_root_id)
        recalled = root._assignment_checks()
        self.assertEqual(len(recalled), 2)
        for index, check in enumerate(recalled):
            check = check.with_user(self.inspector)
            check.get_measurement_matrix_data()
            self._unit_scan(check, units[2:].sorted('suffix', reverse=bool(index)), failed=units[-2:].ids if index == 0 else ())
            check.do_fail() if index == 0 else check.do_pass()
        disposition = root.quality_assignment_disposition_id
        self.assertEqual((disposition.released_qty, disposition.remaining_qty), (3, 2))
        self.assertEqual(self._quant(product, warehouse.lot_stock_id, lot).quantity, 3)
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 2)
        self.assertEqual(len(parent.quality_unit_ids), 7)
        self.assertEqual(raw.move_line_ids.quality_unit_ids, units[:2])
        self.assertEqual(alert.check_id.quality_state, 'fail')

    def test_critical_component_investigation_without_cause_preserves_master_gate_and_final_cause_gate(self):
        alert, _raw, _received, product, lot, warehouse, quarantine, _reservation = self._case(protected=True, good=3)
        finished = alert.production_case_mo_id.product_id
        finished_lot = alert.production_case_mo_id.lot_producing_id
        self.assertEqual((self._quant(finished, warehouse.lot_stock_id, finished_lot).quantity,
                          self._quant(finished, quarantine, finished_lot).quantity), (3, 2))
        master = self.master
        alert.write({'production_master_id': master.id, 'production_assignment_reason': 'Existing narrow critical master'})
        self.assertFalse(alert.reason_id)
        with self.assertRaises(AccessError):
            alert.with_user(self.first).action_send_for_board_approval()
        alert.with_user(master).action_send_for_board_approval()
        request = alert.quality_mrb_request_id
        self.assertIn(product.display_name, request.reason)
        self.assertIn(lot.name, request.reason)
        request.with_user(self.first).action_approve()
        request.with_user(self.second).action_approve()
        self.assertFalse(alert.production_current_decision_id)
        alert.with_user(self.first).action_execute_component_control()
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 5)
        self.assertIn(product.display_name, alert.with_user(master).quality_component_evidence_text)
        self.assertIn('Контроль:', alert.with_user(master).quality_component_evidence_text)
        self.assertEqual(alert.production_route, 'board')
        self.assertTrue(alert.with_user(master).production_case_can_prepare)
        self.assertFalse(alert.with_user(master).production_case_can_escalate,
                         'The case is already at the council; submit a new decision, not another analysis handoff')
        self.assertFalse(alert.with_user(master).production_case_can_confirm)
        self.assertFalse(alert.with_user(master).production_case_can_assign)
        self.assertFalse(alert.with_user(self.outsider).production_case_can_prepare)
        alert.with_user(master).write({'decision_type': 'scrap', 'decision_reason': 'New final decision, no cause yet'})
        alert.with_user(master).action_send_for_board_approval()
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.quality_mrb_request_id.with_user(self.first).action_approve()
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertEqual((self._quant(finished, warehouse.lot_stock_id, finished_lot).quantity,
                          self._quant(finished, quarantine, finished_lot).quantity), (3, 2))

    def test_owner_package_retained_by_native_isolation_and_full_release(self):
        owner = self.env['res.partner'].create({'name': 'Actual component owner'})
        package = self.env['stock.quant.package'].create({'name': 'Actual component package'})
        alert, _raw, _received, product, lot, warehouse, quarantine, _reservation = self._case(owner=owner, package=package)
        root = self._isolate(alert)
        held = root.quality_component_hold_id.move_ids.move_line_ids
        self.assertEqual((held.owner_id, held.package_id, held.result_package_id), (owner, package, package))
        root.get_measurement_matrix_data()
        for sample in root.sample_ids:
            root.update_measurement_visual_result(sample.id, 'yes')
        root.do_pass()
        root.action_release_component_control()
        released = root.quality_component_release_ids.move_ids.move_line_ids
        self.assertEqual((released.owner_id, released.package_id, released.result_package_id), (owner, package, package))
        quant = self._quant(product, warehouse.lot_stock_id, lot)
        self.assertEqual((quant.quantity, quant.owner_id, quant.package_id), (5, owner, package))
        self.assertEqual(sum(self._quant(product, quarantine, lot).mapped('quantity')), 0)

    def test_serial_already_consumed_is_not_recovered_and_other_serial_is_not_substituted(self):
        alert, raw, _received, product, lot, warehouse, quarantine, _reservation = self._case(tracking='serial', prepare=False)
        other = self.env['stock.lot'].create({'name': lot.name + '-OTHER', 'product_id': product.id, 'company_id': self.env.company.id})
        self._receipt(warehouse, product, other, quantity=1)
        wizard = self.env['quality.component.control'].with_user(self.inspector).create({'alert_id': alert.id,
            'consumption_line_id': raw.move_line_ids.id, 'inspector_id': self.inspector.id, 'reason': 'Investigate consumed exact SN'})
        with self.assertRaises(UserError), self.cr.savepoint():
            wizard.action_prepare()
        self.assertEqual(raw.quantity, 1)
        self.assertEqual(self._quant(product, warehouse.lot_stock_id, other).quantity, 1)
        self.assertFalse(self._quant(product, quarantine, lot))
        self.assertFalse(alert.quality_component_check_ids)

    def test_unidentified_other_quarantine_cannot_be_released_as_this_passed_scope(self):
        alert, _raw, _received, product, lot, warehouse, quarantine, _reservation = self._case()
        root = self._isolate(alert)
        root.get_measurement_matrix_data()
        for sample in root.sample_ids:
            root.update_measurement_visual_result(sample.id, 'yes')
        root.do_pass()
        self._receipt(warehouse, product, lot, quantity=2, destination=quarantine)
        with self.assertRaises(UserError), self.cr.savepoint():
            root.action_release_component_control()
        self.assertEqual(self._quant(product, quarantine, lot).quantity, 7)
        self.assertFalse(root.quality_component_release_ids)
        self.assertEqual(root.quality_state, 'pass')

    def test_native_receipt_graph_distinct_from_same_lot_candidate_receipts(self):
        alert, raw, received, product, lot, warehouse, _quarantine, _reservation = self._case(linked_receipt=True)
        other = self._receipt(warehouse, product, lot, quantity=3)
        scope = alert._component_plan(raw.move_line_ids)
        self.assertEqual(scope['supplier_provenance'], 'native_move_graph')
        self.assertEqual(scope['proven_supplier_receipt_line_ids'], received.ids)
        self.assertEqual(set(scope['supplier_receipt_line_ids']), set((received | other).ids))
        self.assertEqual(scope['quantity'], 8)
        self.assertEqual(raw.quantity, 2)
