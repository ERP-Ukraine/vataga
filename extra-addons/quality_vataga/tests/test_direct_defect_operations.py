"""Real Enterprise ORM tests; never treated as locally executed UI acceptance."""
from odoo import Command
from odoo.tests import TransactionCase, tagged, new_test_user
from odoo.exceptions import AccessError, UserError

from .test_native_defect_documents import TestNativeDefectDocuments as Fixtures


@tagged('post_install', '-at_install', 'quality_direct_native')
class TestDirectDefectOperations(TransactionCase):
    _unit_order = Fixtures._unit_order
    _unit_released_order = Fixtures._unit_released_order
    _unit_scan = Fixtures._unit_scan
    _unit_disassembly_fixture = Fixtures._unit_disassembly_fixture
    _create_quarantine_order = Fixtures._create_quarantine_order
    _create_check_for_point = Fixtures._create_check_for_point
    _stage_c_results = Fixtures._stage_c_results
    _actual_material = Fixtures._actual_material

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id = [Command.link(cls.env.ref(group).id) for group in (
            'quality.group_quality_manager', 'stock.group_stock_manager', 'mrp.group_mrp_user')]
        cls.quality_team = cls.env['quality.alert.team'].create({'name': 'Direct native isolated test'})
        cls.operator = new_test_user(cls.env, login='direct-native-operator',
            groups='base.group_user,stock.group_stock_user,mrp.group_mrp_user,quality.group_quality_user')
        cls.no_access = new_test_user(cls.env, login='direct-native-no-stock', groups='base.group_user')

    def _case(self):
        values = self._unit_disassembly_fixture(legacy=False)
        production = values[0]
        warehouse = production.picking_type_id.warehouse_id
        warehouse.action_configure_quality_disassembly()
        case = production.quality_production_case_ids
        self.assertTrue(case.production_native_operations)
        self.assertFalse(case.production_current_decision_id)
        self.assertFalse(case.production_master_id | case.production_executor_id)
        self.assertFalse(self.operator.has_group('quality_vataga.group_quality_production_executor'))
        return values, case.with_user(self.operator)

    def test_scrap_without_assignments_or_approval_and_no_duplicate_posting(self):
        values, case = self._case()
        action = values[0].with_user(self.operator).button_scrap()
        scrap = self.env['stock.scrap'].browse(action['res_id']).with_user(self.operator)
        self.assertEqual(scrap.quality_production_case_id, case)
        self.assertFalse(scrap.quality_native_decision_id)
        self.assertEqual(scrap.scrap_qty, 2)
        self.assertFalse(scrap.move_ids)
        case.invalidate_recordset()
        self.assertTrue(case.quality_native_can_scrap, 'Reopen the existing draft claiming all bad stock')
        self.assertFalse(case.quality_native_can_unbuild)
        self.assertFalse(case.quality_native_can_repair)
        self.assertEqual(case.action_open_native_scrap()['res_id'], scrap.id)
        scrap.action_validate()
        before = scrap.move_ids.ids
        scrap.action_validate()
        self.assertEqual(scrap.move_ids.ids, before)
        self.assertEqual(scrap.state, 'done')
        self.assertEqual(len(scrap.move_ids.move_line_ids.quality_unit_ids), 2)
        self.assertEqual(values[0].quality_disposition_ids.released_qty, 3)
        self.assertFalse(case.production_current_decision_id)

    def test_good_identity_cannot_be_scrapped(self):
        values, case = self._case()
        action = case.action_open_native_scrap()
        scrap = self.env['stock.scrap'].browse(action['res_id']).with_user(self.operator)
        good = values[2].sorted('suffix')[:1]
        with self.assertRaises(UserError), self.env.cr.savepoint():
            scrap.write({'quality_native_unit_ids': [Command.set(good.ids)], 'scrap_qty': 1})
        self.assertFalse(scrap.move_ids)

    def test_cross_document_claim_unbuild_then_scrap_only_remaining_bad_unit(self):
        values, case = self._case()
        action = case.action_open_native_unbuild()
        order = self.env['mrp.unbuild'].browse(action['res_id']).with_user(self.operator)
        self.assertEqual(case.action_open_native_unbuild()['res_id'], order.id)
        order.action_validate()
        before = (order.produce_line_ids | order.consume_line_ids).ids
        order.action_validate()
        self.assertEqual((order.produce_line_ids | order.consume_line_ids).ids, before)
        action = case.action_open_native_scrap()
        scrap = self.env['stock.scrap'].browse(action['res_id']).with_user(self.operator)
        self.assertEqual(scrap.scrap_qty, 1)
        self.assertFalse(scrap.quality_native_unit_ids & order.quality_unit_ids)
        scrap.action_validate()
        self.assertEqual(values[0].quality_disposition_ids.remaining_qty, 0)
        case.invalidate_recordset()
        self.assertFalse(case.quality_native_can_scrap)
        self.assertFalse(case.quality_native_can_unbuild)
        self.assertFalse(case.quality_native_can_repair)
        # Finished-product availability must not revoke authority to sort the
        # components already returned by a completed native unbuild.
        self.assertTrue(case._quality_disassembly_actor_available())

    def test_no_standard_permissions_cannot_open_or_post(self):
        values, case = self._case()
        for method in ('action_open_native_scrap', 'action_open_native_unbuild', 'action_open_native_repair'):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                getattr(case.with_user(self.no_access), method)()
        action = case.action_open_native_scrap()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['stock.scrap'].browse(action['res_id']).with_user(self.no_access).do_scrap()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            case.write({'production_native_operations': False})

    def test_rework_standard_operator_without_decision_creates_fresh_QC(self):
        values, case = self._case()
        action = case.action_open_native_repair()
        repair = self.env['repair.order'].browse(action['res_id']).with_user(self.operator)
        self.assertFalse(repair.quality_c_decision_id)
        self.assertTrue(repair.quality_native_parts)
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_done()
        self.assertEqual(repair.state, 'done')
        self.assertTrue(repair.quality_c_check_id)
        self.assertEqual(values[1].quality_state, 'fail')
        self.assertEqual(repair.quality_c_check_id.quality_state, 'none')

    def _quantity_repair_for_reinspection(self):
        from ..models.production_release import PRODUCTION_DISPOSITION_CONTEXT, PRODUCTION_DISPOSITION_OPERATION
        from ..models.production_residual_stock import case_context
        production, check, quarantine, stock = self._create_quarantine_order()
        production.picking_type_id.warehouse_id.code = 'CAB'
        production.with_context(**{PRODUCTION_DISPOSITION_CONTEXT: PRODUCTION_DISPOSITION_OPERATION}).write({
            'quality_partial_release_enabled': True})
        production.with_context(case_context(self.env)).write({'quality_production_case_enabled': True})
        production.button_mark_done()
        check.get_measurement_matrix_data()
        self._stage_c_results(check, 3, legacy=False)
        case = production.quality_production_case_ids
        self.assertTrue(case.production_native_operations)
        self.assertFalse(production.quality_unit_identity_enabled)
        action = production.with_user(self.operator).action_open_defect_repair()
        repair = self.env['repair.order'].browse(action['res_id']).with_user(self.operator)
        self.assertFalse(repair.quality_c_unit_id)
        self.assertFalse(repair.quality_c_decision_id)
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_done()
        root = repair.quality_c_check_id
        self.assertEqual(root.automatic_sample_count, 1)
        self.assertFalse(root.quality_assignment_unit_ids)
        return production, check, case, root

    def test_quantity_repair_failure_keeps_initial_case_and_cross_case_selection(self):
        production, check, case, root = self._quantity_repair_for_reinspection()
        for inspection in root._assignment_checks().with_user(case.user_id):
            inspection.update_measurement_visual_result(inspection.sample_ids.id, 'no')
            inspection.action_complete_measurement_matrix()
        self.assertEqual(check.quality_state, 'fail')
        self.assertEqual(root.quality_state, 'fail')
        order = production.with_user(self.operator)
        action = order.action_open_defect_scrap()
        self.assertEqual(action['res_model'], 'quality.alert')
        self.assertEqual(action['view_mode'], 'tree,form')
        self.assertIn(case.id, action['domain'][0][2])
        self.assertFalse(action['context']['create'])
        self.assertFalse(case.quality_native_scrap_ids)

    def test_repair_without_individual_labels_keeps_quantity_and_reinspection(self):
        production, check, case, root = self._quantity_repair_for_reinspection()
        for inspection in root._assignment_checks().with_user(case.user_id):
            self.assertEqual(len(inspection.sample_ids), 1)
            inspection.update_measurement_visual_result(inspection.sample_ids.id, 'yes')
            inspection.action_complete_measurement_matrix()
        self.assertEqual(root.quality_assignment_disposition_id.released_qty, 1)
        self.assertEqual(check.quality_state, 'fail')
        releases = root.quality_assignment_disposition_id.release_move_ids.ids
        root.with_user(case.user_id).action_retry_native_repair_distribution()
        self.assertEqual(root.quality_assignment_disposition_id.release_move_ids.ids, releases)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            root.with_user(self.no_access).action_retry_native_repair_distribution()
        scrap_action = production.with_user(self.operator).action_open_defect_scrap()
        scrap = self.env['stock.scrap'].browse(scrap_action['res_id']).with_user(self.operator)
        scrap.action_validate()
        self.assertFalse(scrap.quality_native_unit_ids)
        self.assertTrue(scrap.move_ids)
        self.assertFalse(scrap.move_ids - production._quality_linked_history_moves())

    def test_foreign_quarantine_reservation_blocks_rework_without_posting(self):
        values, case = self._case()
        action = case.action_open_native_repair()
        repair = self.env['repair.order'].browse(action['res_id']).with_user(self.operator)
        repair.action_validate()
        repair.action_repair_start()
        quant = self.env['stock.quant']
        quant._update_reserved_quantity(repair.product_id, repair.location_id, 1,
                                        lot_id=repair.lot_id, strict=True)
        try:
            with self.assertRaises(UserError), self.env.cr.savepoint():
                repair.action_repair_done()
            self.assertEqual(repair.state, 'under_repair')
            self.assertFalse(repair.move_id)
            self.assertFalse(repair.quality_c_check_id)
        finally:
            quant._update_reserved_quantity(repair.product_id, repair.location_id, -1,
                                            lot_id=repair.lot_id, strict=True)
        repair.action_repair_done()
        self.assertEqual(repair.state, 'done')


    def test_fully_good_controlled_order_cannot_enter_native_disposal(self):
        production, units, _quarantine, stock = self._unit_released_order(quantity=1)
        self.assertTrue(production.quality_production_case_enabled)
        self.assertFalse(production.quality_production_case_ids)
        self.assertTrue(production.quality_native_operations)
        self.assertFalse(production.quality_native_can_scrap)
        for method in (production.button_scrap, production.button_unbuild,
                       production.workorder_ids[:1].button_scrap):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                method()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.env['stock.scrap'].create({
                'product_id': production.product_id.id, 'production_id': production.id,
                'lot_id': production.lot_producing_id.id, 'scrap_qty': 1,
                'location_id': stock.id,
            })
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.env['mrp.unbuild'].create({
                'product_id': production.product_id.id, 'mo_id': production.id,
                'bom_id': production.bom_id.id, 'product_qty': 1,
                'product_uom_id': production.product_uom_id.id,
                'location_id': stock.id, 'lot_id': production.lot_producing_id.id,
            })

    def test_workorder_scrap_reuses_the_same_native_bad_scope(self):
        values, case = self._case()
        workorder = values[0].workorder_ids[:1].with_user(self.operator)
        action = workorder.button_scrap()
        self.assertEqual(action['views'], [(False, 'form')])
        scrap = self.env['stock.scrap'].browse(action['res_id'])
        self.assertEqual(scrap.quality_production_case_id, case)
        self.assertEqual(workorder.button_scrap()['res_id'], scrap.id)
        self.assertFalse(scrap.move_ids)
        self.assertFalse(case.production_current_decision_id)
