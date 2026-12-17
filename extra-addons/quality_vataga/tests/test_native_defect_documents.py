"""Requires genuine Enterprise Quality/Shop Floor; never counted as Community acceptance."""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from . import test_component_replacement as fixture
from . import test_quality_check_measurement_matrix as matrix_fixture
from ..models.production_component_replacement import current_component_ids


@tagged('post_install', '-at_install', 'quality_native_simplification')
class TestNativeDefectDocuments(TransactionCase):
    _unit_order = fixture.TestComponentReplacement._unit_order
    _unit_released_order = fixture.TestComponentReplacement._unit_released_order
    _unit_scan = fixture.TestComponentReplacement._unit_scan
    _stage_c_user = fixture.TestComponentReplacement._stage_c_user
    _stage_c_root_cause = fixture.TestComponentReplacement._stage_c_root_cause
    _unit_disassembly_fixture = fixture.TestComponentReplacement._unit_disassembly_fixture
    _create_quarantine_order = fixture.TestComponentReplacement._create_quarantine_order
    _create_check_for_point = fixture.TestComponentReplacement._create_check_for_point
    _draft = fixture.TestComponentReplacement._draft
    _replacement_fixture = fixture.TestComponentReplacement._replacement_fixture
    _actual_material = fixture.TestComponentReplacement._actual_material
    _stage_c_results = matrix_fixture.TestQualityCheckMeasurementMatrix._stage_c_results

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id = [Command.link(cls.env.ref(group).id) for group in (
            'quality.group_quality_manager', 'stock.group_stock_manager', 'mrp.group_mrp_user')]
        cls.quality_team = cls.env['quality.alert.team'].create({'name': 'Native simplification isolated test'})

    def _open_unbuild(self):
        values, case, master, executor = self._draft()
        self.assertFalse(case.quality_disassembly_plan)
        case.with_user(master).action_confirm_ordinary_production()
        action = case.with_user(executor).action_execute_ordinary_production()
        self.assertEqual(action['res_model'], 'mrp.unbuild')
        order = self.env['mrp.unbuild'].browse(action['res_id']).with_user(executor)
        self.assertTrue(order.quality_actual_return)
        self.assertFalse(order.consume_line_ids | order.produce_line_ids)
        return values, case, master, executor, order

    def test_one_bad_output_no_all_children_composition_reopen_and_double_click(self):
        values, case, master, executor, order = self._open_unbuild()
        action = case.with_user(executor).action_prepare_quality_disassembly()
        self.assertEqual(action['res_id'], order.id)
        self.assertEqual(len(case.quality_unbuild_ids), 1)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            case.with_user(master).action_prepare_quality_disassembly()
        order.action_validate()
        move_ids = (order.consume_line_ids | order.produce_line_ids).ids
        self.assertEqual(order.state, 'done')
        self.assertEqual(values[1].quality_state, 'fail')
        order.action_validate()
        self.assertEqual((order.consume_line_ids | order.produce_line_ids).ids, move_ids)

    def test_unexecuted_request_can_return_to_edit_without_stock(self):
        _values, case, _master, executor, order = self._open_unbuild()
        case.write({'production_assignment_reason': 'Correct actual recovery before posting'})
        case.action_revoke_ordinary_production()
        self.assertEqual(order.state, 'cancelled')
        self.assertFalse(case.production_current_decision_id)
        self.assertFalse(case.production_d_requested_by_id)
        self.assertFalse(case.production_d_requested_at)
        self.assertFalse(order.consume_line_ids | order.produce_line_ids)
        with self.assertRaises((AccessError, UserError)), self.env.cr.savepoint():
            order.with_user(executor).action_validate()

    def test_ordinary_component_uncertain_stays_held_then_one_native_transfer(self):
        _values, _case, _master, executor, order = self._open_unbuild()
        order.action_validate()
        line = order.quality_actual_sort_line_ids
        self.assertEqual(len(line), 1)
        self.assertFalse(line.quality_sort_requires_check)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            line.with_user(executor).write({'quality_sort_good_qty': line.quantity, 'quantity': 0})
        order.action_sort_disassembly_components()
        self.assertFalse(order.quality_sort_picking_id)
        self.assertEqual(line.quality_unit_ids._current_stock_line(), line)
        line.with_user(executor).write({'quality_sort_good_qty': line.quantity})
        order.action_sort_disassembly_components()
        picking = order.quality_sort_picking_id
        self.assertEqual(picking.state, 'done')
        self.assertEqual(line.quality_unit_ids._current_stock_line().location_dest_id,
                         order.mo_id.picking_type_id.warehouse_id.lot_stock_id)
        order.action_sort_disassembly_components()
        self.assertEqual(order.quality_sort_picking_id, picking)
        self.assertFalse(order.quality_sort_check_ids)
        self.assertEqual(line.quality_sorted_good_qty, line.quantity)
        self.assertEqual(line.quality_sorted_bad_qty, 0)
        self.assertFalse(order.quality_actual_sort_pending)

    def test_quantity_only_output_uses_actual_returns_without_invented_labels(self):
        from ..models.production_release import PRODUCTION_DISPOSITION_CONTEXT, PRODUCTION_DISPOSITION_OPERATION
        from ..models.production_residual_stock import case_context
        production, check, quarantine, stock = self._create_quarantine_order()
        warehouse = production.picking_type_id.warehouse_id
        warehouse.code = 'CAB'
        raw = self._actual_material(production, stock, quantity=10, tracking='lot')
        production.with_context(**{PRODUCTION_DISPOSITION_CONTEXT: PRODUCTION_DISPOSITION_OPERATION}).write({
            'quality_partial_release_enabled': True})
        production.with_context(case_context(self.env)).write({'quality_production_case_enabled': True})
        production.button_mark_done()
        check.get_measurement_matrix_data()
        self._stage_c_results(check, 3)
        case = production.quality_production_case_ids
        self.assertFalse(production.quality_unit_identity_enabled)
        self.assertFalse(production._quality_scope_units())
        master = self._stage_c_user('quantity-native-master', ['quality_vataga.group_quality_production_master'])
        executor = self._stage_c_user('quantity-native-executor', [
            'quality_vataga.group_quality_production_executor', 'stock.group_stock_user', 'mrp.group_mrp_user'])
        case.write({'production_master_id': master.id, 'production_executor_id': executor.id})
        warehouse.action_configure_quality_disassembly()
        case.with_user(master).write({'decision_type': 'unbuild', 'decision_reason': 'Actual quantity-only return',
                                     'reason_id': self._stage_c_root_cause().id})
        case.with_user(master).action_confirm_ordinary_production()
        action = case.with_user(executor).action_execute_ordinary_production()
        order = self.env['mrp.unbuild'].browse(action['res_id']).with_user(executor)
        self.assertFalse(order.quality_return_requires_ids)
        self.assertFalse(order.quality_unit_ids)
        order.quality_return_line_ids.write({'quantity': 1})  # actual differs from proportional draft suggestion 2
        order.action_validate()
        self.assertEqual(order.state, 'done')
        self.assertEqual(order.quality_recovery_plan['finished_quantity'], 1)
        recovered = order.produce_line_ids.move_line_ids.filtered(lambda line: line.product_id == raw.product_id)
        self.assertEqual(recovered.quantity, 1)
        self.assertEqual(recovered.lot_id, raw.lot_id)
        self.assertFalse(recovered.quality_unit_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=check.lot_id), 3)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, quarantine, lot_id=check.lot_id), 1)
        before = order.produce_line_ids.ids
        order.action_validate()
        self.assertEqual(order.produce_line_ids.ids, before)

    def test_ordinary_bad_component_is_linked_to_transfer_and_scrapped_once(self):
        _values, _case, _master, executor, order = self._open_unbuild()
        order.action_validate()
        line = order.quality_actual_sort_line_ids
        self.assertFalse(line.quality_sort_requires_check)
        line.with_user(executor).write({'quality_sort_bad_qty': line.quantity})
        order.action_sort_disassembly_components()
        picking = order.quality_sort_picking_id
        self.assertEqual(picking.move_line_ids, picking.move_ids.move_line_ids)
        self.assertTrue(picking.move_line_ids)
        scrap = order.quality_component_scrap_ids
        self.assertEqual(len(scrap), 1)
        self.assertEqual(scrap.state, 'done')
        self.assertEqual(scrap.scrap_qty, line.quantity)
        self.assertEqual(scrap.quality_d_source_line_id.picking_id, picking)
        self.assertEqual(line.quality_unit_ids.state, 'scrapped')
        self.assertEqual(line.quality_sorted_good_qty, 0)
        self.assertEqual(line.quality_sorted_bad_qty, line.quantity)
        self.assertFalse(order.quality_actual_sort_pending)
        order.action_sort_disassembly_components()
        self.assertEqual(order.quality_component_scrap_ids, scrap)
        self.assertEqual(order.quality_sort_picking_id, picking)

    def test_configured_component_control_cannot_be_bypassed_by_manual_sort(self):
        values, case, _master, executor, order = self._open_unbuild()
        order.action_validate()
        line = order.quality_actual_sort_line_ids
        values[1].point_id.copy({'name': 'Required recovered component inspection',
            'company_id': case.company_id.id, 'operation_id': False,
            'product_ids': [Command.set(line.product_id.ids)], 'product_category_ids': [Command.clear()],
            'picking_type_ids': [Command.set(order.mo_id.picking_type_id.warehouse_id.int_type_id.ids)],
            'visual_sample_control_required': True})
        line.invalidate_recordset()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            line.with_user(executor).write({'quality_sort_good_qty': line.quantity})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.action_sort_disassembly_components()
        self.assertFalse(order.quality_sort_picking_id)

    def test_replacement_uses_native_parts_without_preapproval_composition_wizard(self):
        values, case, master, executor, spare, _quant, row = self._replacement_fixture()
        case.with_user(master).action_confirm_ordinary_production()
        case.with_user(executor).action_execute_ordinary_production()
        repair = case.production_c_repair_ids.filtered(lambda record: record.quality_c_unit_id.id == row['unit_id']).with_user(executor)
        self.assertTrue(repair.quality_native_parts)
        self.assertFalse(case.quality_replacement_plan)
        old = self.env['stock.move.line'].browse(row['old_line_id'])
        remove, add = self.env['stock.move'].with_user(executor).create([
            {'name': 'Remove actual defective part', 'repair_id': repair.id, 'repair_line_type': 'remove',
             'product_id': old.product_id.id, 'product_uom': old.product_id.uom_id.id,
             'product_uom_qty': 1, 'quality_native_source_line_id': old.id},
            {'name': 'Add actual replacement', 'repair_id': repair.id, 'repair_line_type': 'add',
             'product_id': spare.product_id.id, 'product_uom': spare.product_id.uom_id.id, 'product_uom_qty': 1}])
        repair.action_validate()
        remove.select_physical_unit(values[3][3].code)
        add.select_physical_unit(spare.code)
        repair.action_repair_start()
        repair.action_repair_done()
        self.assertEqual(repair.state, 'done')
        self.assertEqual(repair.quality_c_check_id.quality_state, 'none')
        self.assertEqual(values[1].quality_state, 'fail')
        self.assertIn(spare, current_component_ids(repair.quality_c_unit_id))
        self.assertNotIn(values[3][3], current_component_ids(repair.quality_c_unit_id))
        scraps = self.env['stock.scrap'].search([('quality_replacement_source_id', 'in', remove.move_line_ids.ids)])
        self.assertEqual(len(scraps), 1)
        self.assertEqual(scraps.state, 'done')
        self.assertTrue(repair.quality_removed_scrap_complete)
        view_action = repair.action_view_removed_component_scraps()
        self.assertEqual(view_action['res_model'], 'stock.scrap')
        self.assertEqual(self.env['stock.scrap'].search(view_action['domain']), scraps)
        before = (repair.move_ids | repair.move_id).ids
        repair.action_repair_done()
        self.assertEqual((repair.move_ids | repair.move_id).ids, before)

    def test_native_parts_cannot_smuggle_foreign_links_or_posted_state(self):
        _values, case, master, executor, _spare, _quant, _row = self._replacement_fixture()
        case.with_user(master).action_confirm_ordinary_production()
        case.with_user(executor).action_execute_ordinary_production()
        repair = case.production_c_repair_ids[0].with_user(executor)
        for forged in ({'state': 'done'}, {'picking_id': 1}, {'production_id': repair.quality_c_alert_id.production_case_mo_id.id}):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                repair.write({'move_ids': [Command.create(dict(name='Forged', repair_line_type='add',
                    product_id=repair.product_id.id, product_uom=repair.product_uom.id, product_uom_qty=1, **forged))]})
