"""Native Repair replacement: real reservations, disposition, composition, value."""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from . import test_production_disassembly_mixed as mixed
from . import test_production_case_repair as repair_tests
from ..models.production_component_replacement import current_component_ids


@tagged('post_install', '-at_install', 'component_replacement')
class TestComponentReplacement(TransactionCase):
    _unit_order = mixed.TestDisassemblyMixed._unit_order
    _unit_released_order = mixed.TestDisassemblyMixed._unit_released_order
    _unit_scan = mixed.TestDisassemblyMixed._unit_scan
    _stage_c_user = mixed.TestDisassemblyMixed._stage_c_user
    _stage_c_root_cause = mixed.TestDisassemblyMixed._stage_c_root_cause
    _unit_disassembly_fixture = mixed.TestDisassemblyMixed._unit_disassembly_fixture
    _unit_managed_disassembly = mixed.TestDisassemblyMixed._unit_managed_disassembly
    _create_quarantine_order = mixed.TestDisassemblyMixed._create_quarantine_order
    _create_check_for_point = mixed.TestDisassemblyMixed._create_check_for_point
    _draft = mixed.TestDisassemblyMixed._draft
    _plan = mixed.TestDisassemblyMixed._plan
    _actual_material = mixed.TestDisassemblyMixed._actual_material
    _finish = repair_tests.TestProductionCaseRepair._finish
    _inspect = repair_tests.TestProductionCaseRepair._inspect

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id = [Command.link(cls.env.ref(name).id) for name in (
            'quality.group_quality_manager', 'stock.group_stock_manager', 'mrp.group_mrp_user')]
        cls.quality_team = cls.env['quality.alert.team'].create({'name': 'AQC-C-TEST D replacement'})

    def _replacement_fixture(self, *, analog=False, serial=False):
        values, case, master, executor = self._draft()
        production, original, children, parents, source, _inspection, stock = values
        options = {'quantity': 1, 'lot_name': 'AQC-C-TEST new replacement'}
        if not analog and not serial:
            options['previous_production'] = parents.production_id
        if serial:
            options['tracking'] = 'serial'
        _spare_mo, spare, _q, _s = self._unit_released_order(**options)
        case.write({'decision_type': 'repair', 'production_case_proposal': 'repair', 'user_id': case.env.uid})
        original.point_id.write({'visual_sample_control_required': True})
        quant = self.env['stock.quant'].search([('product_id', '=', spare.product_id.id),
            ('lot_id', '=', spare.lot_id.id), ('location_id', '=', stock.id)])
        self.assertEqual(len(quant), 1)
        row = {'unit_id': children[3].id, 'old_line_id': parents[3]._current_stock_line().id,
            'old_unit_id': parents[3].id, 'old_quantity': 1, 'new_quant_id': quant.id,
            'new_unit_id': spare.id, 'new_quantity': 1,
            'analog_reason': 'AQC-C-TEST explicit alternate SKU' if analog or serial else ''}
        return values, case, master, executor, spare, quant, row

    def _save_plan(self, case, rows):
        wizard = self.env['quality.component.replacement'].with_user(case.env.user).with_context(
            default_alert_id=case.id).create({'reason': 'AQC-C-TEST actual defective component and explicit new part',
                'line_ids': [Command.create(row) for row in rows]})
        wizard.action_confirm()
        return wizard

    def _approve_replacement(self, fixture):
        values, case, master, executor, _spare, _quant, row = fixture
        self._save_plan(case, [row])
        case.with_user(master).action_confirm_ordinary_production()
        case.with_user(executor).action_execute_ordinary_production()
        repair = case.production_c_repair_ids.filtered(lambda order: order.quality_c_unit_id.id == row['unit_id'])
        self.assertEqual(len(repair), 1)
        return repair.with_user(executor)

    def test_native_replacement_choices_keep_proven_components_and_default_same_product(self):
        values, case, _master, _executor, spare, quant, data = self._replacement_fixture()
        wizard = self.env['quality.component.replacement'].with_context(default_alert_id=case.id).new({'alert_id': case.id})
        row = self.env['quality.component.replacement.line'].new({'wizard_id': wizard, 'unit_id': data['unit_id']})
        old = self.env['stock.move.line'].browse(data['old_line_id'])
        self.assertIn(old, row.available_old_line_ids)
        unrelated = values[3].filtered(lambda unit: unit.id != data['old_unit_id'])[:1]._current_stock_line()
        self.assertFalse(unrelated & row.available_old_line_ids)
        row.old_line_id = old
        row._onchange_old_component()
        self.assertEqual(row.old_unit_id.id, data['old_unit_id'])
        self.assertEqual(row.replacement_product_id, old.product_id)
        self.assertIn(quant, row.available_new_quant_ids)
        self.assertFalse(case.quality_replacement_plan)
        self.assertFalse(case.production_c_repair_ids)

    def test_new_replacement_row_keeps_parent_and_empty_draft_has_no_scope(self):
        _values, case, _master, _executor, _spare, _quant, data = self._replacement_fixture()
        empty = self.env['quality.component.replacement'].new({})
        self.assertFalse(empty.scope_unit_ids | empty.single_unit_id)
        self.assertFalse(empty.scope_line_ids)
        wizard = self.env['quality.component.replacement'].with_context(default_alert_id=case.id).new({'alert_id': case.id})
        row = self.env['quality.component.replacement.line'].new({
            'wizard_id': wizard, 'unit_id': data['unit_id']})
        row._onchange_old_component()
        self.assertEqual(row.wizard_id, wizard)
        self.assertIn(self.env['stock.move.line'].browse(data['old_line_id']), row.available_old_line_ids)
        self.assertFalse(case.quality_replacement_plan)
        self.assertFalse(case.production_c_repair_ids)

        # The native add-row RPC has context but no saved inverse parent yet.
        extra = self.env['quality.component.replacement.line'].with_context(
            default_alert_id=case.id).new({'unit_id': data['unit_id']})
        old = self.env['stock.move.line'].browse(data['old_line_id'])
        self.assertIn(old, extra.available_old_line_ids)
        extra.old_line_id = old
        extra._onchange_old_component()
        self.assertEqual(extra.replacement_product_id, old.product_id)
        self.assertTrue(extra.available_new_quant_ids)
        unauthorized = self.env['quality.component.replacement.line'].with_user(
            self.env.ref('base.public_user')).with_context(default_alert_id=case.id).new({'unit_id': data['unit_id']})
        with self.assertRaises(AccessError):
            unauthorized.available_old_line_ids

    def test_replacement_exact_ID_native_remove_add_reserve_scrap_PASS(self):
        fixture = self._replacement_fixture()
        values, case, master, executor, spare, quant, row = fixture
        production, original, children, parents, _source, _inspection, stock = values
        repair = self._approve_replacement(fixture)
        self.assertFalse(repair.move_ids)
        repair.action_validate()
        self.assertEqual(quant.reserved_quantity, 1)
        self.assertEqual(len(repair.move_ids), 2)
        repair.action_repair_start()
        repair.action_repair_done()
        removed = repair.move_ids.filtered(lambda move: move.repair_line_type == 'remove').move_line_ids
        added = repair.move_ids.filtered(lambda move: move.repair_line_type == 'add').move_line_ids
        self.assertEqual(removed.quality_unit_ids, parents[3:4])
        self.assertEqual(removed.location_id, production.production_location_id)
        self.assertEqual(removed.location_dest_id, production.picking_type_id.warehouse_id.quality_disassembly_defect_location_id)
        self.assertEqual(added.quality_unit_ids, spare)
        self.assertEqual(added.location_id, stock)
        self.assertEqual(added.location_dest_id, production.production_location_id)
        self.assertEqual(quant.quantity, 0)
        self.assertEqual(quant.reserved_quantity, 0)
        self.assertEqual(current_component_ids(children[3]), spare)
        self.assertEqual(children[3].parent_ids, parents[3:4])
        self.assertEqual(repair.move_id.move_line_ids.quality_unit_ids, children[3:4])
        self.assertTrue(repair.quality_c_check_id)
        self.assertEqual(children[3]._current_stock_line().location_dest_id, repair.location_id)
        repair.action_scrap_removed_components()
        scrap = self.env['stock.scrap'].search([('quality_replacement_source_id', '=', removed.id)])
        self.assertEqual(scrap.state, 'done')
        self.assertEqual(scrap.move_ids.move_line_ids.quality_unit_ids, parents[3:4])
        self.assertEqual(parents[3].state, 'scrapped')
        self._inspect(repair.quality_c_check_id, case.env.user)
        self.assertEqual(children[3]._current_stock_line().location_dest_id, stock)
        self.assertEqual(original.quality_state, 'fail')
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        documents = repair.move_ids | repair.move_id
        repair.action_repair_done()
        repair.action_scrap_removed_components()
        self.assertEqual(repair.move_ids | repair.move_id, documents)
        self.assertEqual(self.env['stock.scrap'].search([('quality_replacement_source_id', '=', removed.id)]), scrap)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            repair.with_user(master).action_repair_done()

    def test_replacement_absent_reserved_part_rolls_back_before_any_movement(self):
        fixture = self._replacement_fixture()
        values, _case, _master, _executor, spare, quant, _row = fixture
        repair = self._approve_replacement(fixture)
        demand = self.env['stock.move'].create({'name': 'AQC-C-TEST external reservation',
            'product_id': spare.product_id.id, 'product_uom': spare.product_id.uom_id.id, 'product_uom_qty': 1,
            'company_id': spare.company_id.id, 'location_id': values[6].id,
            'location_dest_id': values[0].production_location_id.id})
        demand._action_confirm(merge=False)
        demand.select_physical_unit(spare.code, 'reserve')
        with self.assertRaises(UserError), self.env.cr.savepoint():
            repair.action_validate()
        self.assertEqual(repair.state, 'draft')
        self.assertFalse(repair.move_ids | repair.move_id)
        self.assertEqual(quant.quantity, 1)
        self.assertEqual(quant.reserved_quantity, 1)
        self.assertEqual(demand.move_line_ids.quality_unit_ids, spare)

    def test_replacement_analog_requires_explicit_approved_reason(self):
        fixture = self._replacement_fixture(analog=True)
        values, case, master, _executor, spare, _quant, row = fixture
        self.assertNotEqual(spare.product_id, values[3].product_id)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._save_plan(case, [dict(row, analog_reason='')])
        repair = self._approve_replacement(fixture)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._save_plan(case, [row])
        self._finish(repair, repair.env.user)
        self.assertEqual(repair.move_ids.filtered(lambda move: move.repair_line_type == 'add').product_id, spare.product_id)
        self.assertIn('explicit alternate SKU', str(case.production_current_decision_id.scope))

    def test_replacement_cancel_confirmed_releases_only_own_new_reservation(self):
        fixture = self._replacement_fixture()
        _values, _case, _master, _executor, _spare, quant, _row = fixture
        repair = self._approve_replacement(fixture)
        repair.action_validate()
        self.assertEqual(quant.reserved_quantity, 1)
        repair.action_repair_start()
        repair.action_repair_cancel()
        self.assertEqual(repair.state, 'cancel')
        self.assertEqual(set(repair.move_ids.mapped('state')), {'cancel'})
        self.assertEqual(quant.quantity, 1)
        self.assertEqual(quant.reserved_quantity, 0)
        self.assertFalse(repair.move_id or repair.quality_c_check_id)

    def test_replacement_forged_plan_links_and_part_lines_denied(self):
        fixture = self._replacement_fixture()
        _values, case, _master, _executor, _spare, _quant, row = fixture
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            case.write({'quality_replacement_plan': {'rows': [row]}})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._save_plan(case, [row, row])
        repair = self._approve_replacement(fixture)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['stock.move'].with_context(default_repair_id=repair.id).create({
                'name': 'Forged Remove', 'repair_line_type': 'remove', 'product_id': repair.product_id.id,
                'product_uom': repair.product_uom.id, 'location_id': repair.location_id.id,
                'location_dest_id': repair.location_id.id})
        repair.action_validate()
        move = repair.move_ids[:1]
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            move.write({'sequence': 456})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            move.move_line_ids.write({'quantity': 9})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            move._action_done()

    def test_replacement_serial_alternate_preserves_real_SN_and_ID(self):
        fixture = self._replacement_fixture(serial=True)
        repair = self._approve_replacement(fixture)
        self._finish(repair, repair.env.user)
        added = repair.move_ids.filtered(lambda move: move.repair_line_type == 'add').move_line_ids
        self.assertEqual(added.lot_id, fixture[4].lot_id)
        self.assertEqual(added.quality_unit_ids, fixture[4])
        self.assertEqual(added.quantity, 1)

    def _new_failed_case(self, root, case, master, executor, kind='repair'):
        self._inspect(root, case.env.user, failed=True)
        following = root.quality_assignment_alert_id.with_user(case.env.user)
        self.assertTrue(following)
        following.write({'production_master_id': master.id, 'production_executor_id': executor.id,
            'production_assignment_reason': 'AQC-C-TEST new case after real Repair FAIL',
            'decision_type': kind, 'production_case_proposal': kind,
            'decision_reason': 'AQC-C-TEST explicitly decide the same held physical ID',
            'reason_id': self._stage_c_root_cause().id, 'user_id': case.env.uid})
        return following

    def test_replacement_repeat_FAIL_and_unbuild_recovers_latest_part_only(self):
        fixture = self._replacement_fixture()
        values, case, master, executor, spare, _quant, row = fixture
        production, original, children, parents, _source, _inspection, stock = values
        repair = self._approve_replacement(fixture)
        root = self._finish(repair, executor)
        next_case = self._new_failed_case(root, case, master, executor)
        _spare_mo, next_spare, _q, _s = self._unit_released_order(quantity=1,
            previous_production=spare.production_id, lot_name='AQC-C-TEST replacement second lot')
        quant = self.env['stock.quant'].search([('product_id', '=', next_spare.product_id.id),
            ('lot_id', '=', next_spare.lot_id.id), ('location_id', '=', stock.id)])
        added = repair.move_ids.filtered(lambda move: move.repair_line_type == 'add').move_line_ids
        second_row = dict(row, old_line_id=added.id, old_unit_id=spare.id,
            new_quant_id=quant.id, new_unit_id=next_spare.id)
        self._save_plan(next_case, [second_row])
        next_case.with_user(master).action_confirm_ordinary_production()
        next_case.with_user(executor).action_execute_ordinary_production()
        second = next_case.production_c_repair_ids.with_user(executor)
        second_root = self._finish(second, executor)
        self.assertEqual(current_component_ids(children[3]), next_spare)
        self.assertEqual(second.quality_c_unit_id, children[3:4])
        d_case = self._new_failed_case(second_root, case, master, executor, 'unbuild')
        d_case.with_user(master).action_confirm_ordinary_production()
        d_case.with_user(executor).action_execute_ordinary_production()
        order = self._unit_managed_disassembly(d_case, second.move_id.move_line_ids, children[3:4], executor)
        order.action_validate()
        recovered = order.produce_line_ids.filtered(lambda move: move.product_id != production.product_id).move_line_ids
        self.assertEqual(recovered.quality_unit_ids, next_spare)
        self.assertEqual(recovered.lot_id, next_spare.lot_id)
        self.assertNotIn(spare, recovered.quality_unit_ids)
        self.assertNotIn(parents[3], recovered.quality_unit_ids)
        self.assertEqual(parents[3].current_line_id.location_dest_id, production.picking_type_id.warehouse_id.quality_disassembly_defect_location_id)
        self.assertEqual(spare.current_line_id.location_dest_id, production.picking_type_id.warehouse_id.quality_disassembly_defect_location_id)
        self.assertEqual(children[3].state, 'unbuilt')
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        self.assertEqual(original.quality_state, 'fail')
        self.assertEqual(root.quality_state, 'fail')
        self.assertEqual(second_root.quality_state, 'fail')

    def test_replacement_ordinary_material_native_value_and_no_second_stock_consumption(self):
        values, case, master, executor = self._draft()
        production, original, children, _parents, _source, _inspection, stock = values
        old = self._actual_material(production, stock, quantity=10)
        product = self.env['product.product'].create({'name': 'AQC-C-TEST alternate raw8',
            'type': 'product', 'tracking': 'lot', 'standard_price': 8})
        lot = self.env['stock.lot'].create({'name': 'AQC-C-TEST new raw8 lot',
            'product_id': product.id, 'company_id': production.company_id.id})
        receipt = self.env['stock.move'].create({'name': 'AQC-C-TEST actual alternate receipt',
            'product_id': product.id, 'product_uom': product.uom_id.id, 'product_uom_qty': 2,
            'company_id': production.company_id.id, 'location_id': self.env.ref('stock.stock_location_suppliers').id,
            'location_dest_id': stock.id, 'move_line_ids': [Command.create({'product_id': product.id,
                'product_uom_id': product.uom_id.id, 'quantity': 2, 'lot_id': lot.id,
                'location_id': self.env.ref('stock.stock_location_suppliers').id, 'location_dest_id': stock.id})]})
        receipt._action_confirm(merge=False)
        receipt.picked = True
        receipt._action_done()
        quant = self.env['stock.quant'].search([('product_id', '=', product.id),
            ('lot_id', '=', lot.id), ('location_id', '=', stock.id)])
        case.write({'decision_type': 'repair', 'production_case_proposal': 'repair', 'user_id': case.env.uid})
        original.point_id.write({'visual_sample_control_required': True})
        self._save_plan(case, [{'unit_id': children[3].id, 'old_line_id': old.id,
            'old_quantity': 2, 'new_quant_id': quant.id, 'new_quantity': 2,
            'analog_reason': 'AQC-C-TEST exact alternate raw8 approved in C'}])
        case.with_user(master).action_confirm_ordinary_production()
        case.with_user(executor).action_execute_ordinary_production()
        repair = case.production_c_repair_ids.filtered(lambda order: order.quality_c_unit_id == children[3]).with_user(executor)
        self._finish(repair, executor)
        removed = repair.move_ids.filtered(lambda move: move.repair_line_type == 'remove')
        added = repair.move_ids.filtered(lambda move: move.repair_line_type == 'add')
        self.assertEqual(removed.move_line_ids.lot_id, old.lot_id)
        self.assertEqual(removed.location_id, production.production_location_id)
        self.assertEqual(quant.quantity, 0)
        self.assertEqual(quant.reserved_quantity, 0)
        if 'stock_valuation_layer_ids' in removed._fields:
            self.assertAlmostEqual(sum(removed.sudo().stock_valuation_layer_ids.mapped('value')), 12)
            self.assertAlmostEqual(sum(added.sudo().stock_valuation_layer_ids.mapped('value')), -16)
            self.assertFalse(repair.move_id.sudo().stock_valuation_layer_ids)
        repair.action_scrap_removed_components()
        scrap = self.env['stock.scrap'].search([('quality_replacement_source_id', '=', removed.move_line_ids.id)])
        self.assertEqual(scrap.location_id, removed.location_dest_id)
        self.assertEqual(scrap.move_ids.move_line_ids.quantity, 2)
        self.assertEqual(old.quantity_product_uom, 10)
        if 'stock_valuation_layer_ids' in scrap.move_ids._fields:
            self.assertAlmostEqual(sum(scrap.move_ids.sudo().stock_valuation_layer_ids.mapped('value')), -12)
        self.assertEqual(original.quality_state, 'fail')
        d_case = self._new_failed_case(repair.quality_c_check_id, case, master, executor, 'unbuild')
        self._plan(d_case, children[:0], [dict(unit_id=child.id, raw_line_id=old.id, quantity=2)
            for child in children - children[3]])
        d_case.with_user(master).action_confirm_ordinary_production()
        d_case.with_user(executor).action_execute_ordinary_production()
        order = self._unit_managed_disassembly(d_case, repair.move_id.move_line_ids, children[3:4], executor)
        order.action_validate()
        recovered = order.produce_line_ids.filtered(lambda move: move.product_id == product)
        self.assertEqual(recovered.move_line_ids.lot_id, lot)
        self.assertEqual(recovered.move_line_ids.quantity, 2)
        self.assertFalse(order.produce_line_ids.filtered(lambda move: move.product_id == old.product_id))
        if 'stock_valuation_layer_ids' in recovered._fields:
            self.assertAlmostEqual(sum(recovered.sudo().stock_valuation_layer_ids.mapped('value')), 16)

    def test_replacement_critical_MRB_same_plan_all_votes_and_no_master_execution(self):
        fixture = self._replacement_fixture(analog=True)
        values, case, master, _executor, _spare, _quant, row = fixture
        first = self._stage_c_user('Replacement board executor %s' % case.id,
            ['quality_vataga.group_quality_board_approval', 'stock.group_stock_user', 'mrp.group_mrp_user'])
        second = self._stage_c_user('Replacement board voter %s' % case.id,
            ['quality_vataga.group_quality_board_approval'])
        category = self.env['approval.category'].create({'name': 'AQC-C-TEST replacement MRB',
            'company_id': case.company_id.id, 'approval_minimum': 2, 'manager_approval': False,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True}) for user in first | second]})
        team = self.env['quality.alert.team'].create({'name': 'AQC-C-TEST replacement board', 'quality_mrb_category_id': category.id})
        case.write({'team_id': team.id, 'approval_user_id': first.id})
        self._save_plan(case, [row])
        case.with_user(master).action_send_for_board_approval()
        request = case.quality_mrb_request_id
        self.assertIn('replacement_plan', str(request.quality_mrb_snapshot))
        request.with_user(first).action_approve()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            case.with_user(first).action_execute_board_quarantine()
        request.with_user(second).action_approve()
        case.with_user(first).action_execute_board_quarantine()
        repair = case.production_c_repair_ids.filtered(lambda order: order.quality_c_unit_id.id == row['unit_id'])
        self._finish(repair, first)
        self.assertEqual(repair.state, 'done')
        self.assertEqual(values[1].quality_state, 'fail')

    def test_replacement_new_part_consumed_after_explicit_unreserve_blocks_remove(self):
        fixture = self._replacement_fixture()
        values, _case, _master, executor, spare, quant, _row = fixture
        repair = self._approve_replacement(fixture)
        repair.action_validate()
        repair.action_unreserve()
        self.assertEqual(quant.reserved_quantity, 0)
        other = self.env['stock.move'].create({'name': 'AQC-C-TEST actual other consumption',
            'product_id': spare.product_id.id, 'product_uom': spare.product_id.uom_id.id, 'product_uom_qty': 1,
            'company_id': spare.company_id.id, 'location_id': values[6].id,
            'location_dest_id': values[0].production_location_id.id})
        other._action_confirm(merge=False)
        other.select_physical_unit(spare.code, 'pick')
        other._action_done()
        repair.action_repair_start()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            repair.action_repair_done()
        self.assertFalse(repair.move_id)
        self.assertFalse(repair.move_ids.filtered(lambda move: move.state == 'done'))
        self.assertEqual(spare._current_stock_line(), other.move_line_ids)
        self.assertEqual(quant.quantity, 0)
        repair.action_repair_cancel()
        self.assertEqual(repair.state, 'cancel')
        self.assertEqual(quant.quantity, 0)

    def test_replacement_no_plan_or_wrong_held_ID_cannot_enable_native_parts(self):
        fixture = self._replacement_fixture()
        values, case, master, executor, _spare, _quant, row = fixture
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._save_plan(case, [dict(row, unit_id=values[2][0].id)])
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._save_plan(case, [dict(row, old_unit_id=values[3][0].id)])
        case.with_user(master).action_confirm_ordinary_production()
        case.with_user(executor).action_execute_ordinary_production()
        repair = case.production_c_repair_ids[:1].with_user(executor)
        from ..models.production_case_repair import repair_context
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['stock.move'].with_user(executor).with_context(repair_context(self.env)).create({
                'name': 'No approved replacement plan', 'repair_id': repair.id, 'repair_line_type': 'add',
                'product_id': row['new_quant_id'] and fixture[4].product_id.id,
                'product_uom': self.env.ref('uom.product_uom_unit').id, 'product_uom_qty': 1,
                'company_id': case.company_id.id, 'location_id': values[6].id,
                'location_dest_id': values[0].production_location_id.id})

    def test_replacement_draft_plan_can_be_withdrawn_without_moving_stock(self):
        fixture = self._replacement_fixture()
        _values, case, master, executor, _spare, quant, row = fixture
        self._save_plan(case, [row])
        self.assertTrue(case.quality_replacement_plan)
        self._save_plan(case, [])
        self.assertFalse(case.quality_replacement_plan)
        self.assertEqual(quant.quantity, 1)
        self.assertEqual(quant.reserved_quantity, 0)
        case.with_user(master).action_confirm_ordinary_production()
        case.with_user(executor).action_execute_ordinary_production()
        self.assertFalse(case.production_c_repair_ids.move_ids)
