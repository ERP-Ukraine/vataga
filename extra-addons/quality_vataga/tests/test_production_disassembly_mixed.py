"""D native stock integration: approved partition, actual raw makeup and reuse."""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from . import test_quality_check_measurement_matrix as unit_fixture


@tagged('post_install', '-at_install', 'd_mixed_plan')
class TestDisassemblyMixed(TransactionCase):
    _unit_order = unit_fixture.TestQualityCheckMeasurementMatrix._unit_order
    _unit_released_order = unit_fixture.TestQualityCheckMeasurementMatrix._unit_released_order
    _unit_scan = unit_fixture.TestQualityCheckMeasurementMatrix._unit_scan
    _unit_continue_order = unit_fixture.TestQualityCheckMeasurementMatrix._unit_continue_order
    _stage_c_user = unit_fixture.TestQualityCheckMeasurementMatrix._stage_c_user
    _stage_c_root_cause = unit_fixture.TestQualityCheckMeasurementMatrix._stage_c_root_cause
    _create_quarantine_order = unit_fixture.TestQualityCheckMeasurementMatrix._create_quarantine_order
    _create_check_for_point = unit_fixture.TestQualityCheckMeasurementMatrix._create_check_for_point
    _unit_disassembly_fixture = unit_fixture.TestQualityCheckMeasurementMatrix._unit_disassembly_fixture
    _unit_managed_disassembly = unit_fixture.TestQualityCheckMeasurementMatrix._unit_managed_disassembly

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id = [Command.link(cls.env.ref(name).id) for name in (
            'quality.group_quality_manager', 'stock.group_stock_manager', 'mrp.group_mrp_user')]
        cls.quality_team = cls.env['quality.alert.team'].create({'name': 'AQC-C-TEST D mixed'})

    def _draft(self, fixture=None):
        values = fixture or self._unit_disassembly_fixture()
        production, check, children, parents, source, _inspection, stock = values
        coordinator = self._stage_c_user('D plan coordinator %s' % production.id, [
            'quality.group_quality_manager', 'stock.group_stock_manager', 'mrp.group_mrp_user'])
        case = production.quality_production_case_ids.with_user(coordinator)
        self.assertEqual(len(case), 1)
        master = self._stage_c_user('D plan master %s' % production.id, ['quality_vataga.group_quality_production_master'])
        executor = self._stage_c_user('D plan executor %s' % production.id, [
            'quality_vataga.group_quality_production_executor', 'stock.group_stock_user', 'mrp.group_mrp_user'])
        case.write({'production_master_id': master.id, 'production_executor_id': executor.id,
            'production_assignment_reason': 'AQC-C-TEST explicit distinct plan actors'})
        case.with_user(master).write({'decision_type': 'unbuild', 'decision_reason': 'AQC-C-TEST mixed exact IDs',
            'reason_id': self._stage_c_root_cause().id})
        production.picking_type_id.warehouse_id.with_user(coordinator).action_configure_quality_disassembly()
        return values, case, master, executor

    def _plan(self, case, scrap, lines=()):
        wizard = self.env['quality.disassembly.plan'].with_user(case.env.user).with_context(default_alert_id=case.id).create({
            'scrap_unit_ids': [Command.set(scrap.ids)], 'reason': 'AQC-C-TEST verified actual makeup',
            'line_ids': [Command.create(row) for row in lines]})
        wizard.action_confirm()
        return wizard

    def _approve(self, case, master, executor):
        case.with_user(master).action_confirm_ordinary_production()
        case.with_user(executor).action_execute_ordinary_production()

    def test_d_mixed_five_three_scrap_one_unbuild_one_preserves_native_balance(self):
        values, case, master, executor = self._draft()
        production, original, children, parents, source, _inspection, stock = values
        self._plan(case, children[3:4])
        self._approve(case, master, executor)
        self.assertEqual(children[3].state, 'scrapped')
        self.assertEqual(children[4].state, 'active')
        self.assertEqual(case.production_disposition_id.disposed_qty, 1)
        self.assertEqual(case.production_disposition_id.remaining_qty, 1)
        scrap = case.production_residual_operation_ids.scrap_id
        self.assertEqual(scrap.move_ids.move_line_ids.quality_unit_ids, children[3:4])
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._unit_managed_disassembly(case, source, children[3:4], executor)
        order = self._unit_managed_disassembly(case, source, children[4:], executor)
        order.action_validate()
        self.assertEqual(order.state, 'done')
        self.assertEqual(children[4].state, 'unbuilt')
        self.assertEqual(order.produce_line_ids.filtered(lambda move: move.product_id != production.product_id).move_line_ids.quality_unit_ids, parents[4:])
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        self.assertEqual(case.production_disposition_id.remaining_qty, 0)
        self.assertEqual(original.quality_state, 'fail')
        self.assertTrue(children.lot_id.exists())
        case.with_user(executor).action_execute_ordinary_production()
        order.action_validate()
        self.assertEqual(case.production_residual_operation_ids.scrap_id, scrap)
        self.assertEqual(len(order.consume_line_ids), 0)  # native reverse moves use unbuild_id
        self.assertEqual(sum(self.env['stock.quant'].search([
            ('product_id', '=', production.product_id.id), ('lot_id', '=', children.lot_id.id),
            ('location_id', '=', stock.id)]).mapped('quantity')), 3)

    def test_d_plan_cannot_include_good_or_every_bad_ID_or_public_JSON(self):
        values, case, master, executor = self._draft()
        children = values[2]
        for selected in (children[:1], children[3:]):
            with self.subTest(ids=selected.ids), self.assertRaises(UserError), self.env.cr.savepoint():
                self._plan(case, selected)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            case.write({'quality_disassembly_plan': {'scrap_unit_ids': children[:1].ids}})
        self._plan(case, children[3:4])
        case.with_user(master).action_confirm_ordinary_production()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._plan(case, children[4:])
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            case.with_user(master).action_execute_ordinary_production()

    def _actual_material(self, production, stock, quantity=10, mass=False, split=False, tracking='lot'):
        values = {'name': 'AQC-C-TEST actual anonymous D material',
            'type': 'product', 'tracking': tracking, 'standard_price': 6}
        if mass:
            values.update(uom_id=self.env.ref('uom.product_uom_kgm').id,
                uom_po_id=self.env.ref('uom.product_uom_kgm').id)
        product = self.env['product.product'].create(values)
        lot = (self.env['stock.lot'].create({'name': 'AQC-C-TEST D actual raw', 'product_id': product.id,
            'company_id': production.company_id.id}) if tracking != 'none' else self.env['stock.lot'])
        self.env['stock.quant']._update_available_quantity(product, stock, quantity, lot_id=lot)
        move = self.env['stock.move'].create({'name': 'AQC-C-TEST actual raw consumption',
            'product_id': product.id, 'product_uom': product.uom_id.id, 'product_uom_qty': quantity,
            'company_id': production.company_id.id, 'location_id': stock.id,
            'location_dest_id': production.production_location_id.id, 'raw_material_production_id': production.id})
        move._action_confirm(merge=False)
        move.move_line_ids.unlink()
        move.write({'move_line_ids': [Command.create({'product_id': product.id, 'product_uom_id': product.uom_id.id,
            'quantity': quantity / 2 if split else quantity, 'lot_id': lot.id, 'location_id': stock.id,
            'location_dest_id': production.production_location_id.id, 'picked': True})
            for _part in range(2 if split else 1)], 'picked': True})
        move._action_done()
        return move.move_line_ids

    def test_d_ordinary_material_requires_partition_recovers_only_actual_lot_and_amount(self):
        values, case, master, executor = self._draft()
        production, _check, children, _parents, source, _inspection, stock = values
        raw = self._actual_material(production, stock)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._plan(case, children[3:4])
        rows = [{'unit_id': unit.id, 'raw_line_id': raw.id, 'quantity': 2} for unit in children]
        self._plan(case, children[3:4], rows)
        self._approve(case, master, executor)
        order = self._unit_managed_disassembly(case, source, children[4:], executor)
        order.action_validate()
        recovered = order.produce_line_ids.move_line_ids.filtered(lambda line: line.product_id == raw.product_id)
        self.assertEqual(recovered.quantity, 2)
        self.assertEqual(recovered.lot_id, raw.lot_id)
        self.assertFalse(recovered.quality_unit_ids)
        self.assertEqual(recovered.move_id.origin_returned_move_id, raw.move_id)
        self.assertEqual(raw.quantity, 10)
        if 'stock_valuation_layer_ids' in recovered.move_id._fields:
            self.assertAlmostEqual(sum(recovered.move_id.sudo().stock_valuation_layer_ids.mapped('value')), 12)

    def test_d_composition_overallocation_foreign_line_and_duplicate_are_rejected(self):
        values, case, master, executor = self._draft()
        production, _check, children, _parents, _source, _inspection, stock = values
        raw = self._actual_material(production, stock)
        rows = [{'unit_id': unit.id, 'raw_line_id': raw.id, 'quantity': 2} for unit in children]
        for bad in (rows[:-1], rows + rows[:1], [dict(row, quantity=3) for row in rows]):
            with self.subTest(rows=bad), self.assertRaises(UserError), self.env.cr.savepoint():
                self._plan(case, children[:0], bad)

    def _ordinary_recovery(self):
        values, case, master, executor = self._draft()
        production, _check, children, _parents, source, _inspection, stock = values
        raw = self._actual_material(production, stock)
        self._plan(case, children[3:4], [{'unit_id': unit.id, 'raw_line_id': raw.id, 'quantity': 2} for unit in children])
        self._approve(case, master, executor)
        order = self._unit_managed_disassembly(case, source, children[4:], executor)
        order.action_validate()
        return values, case, executor, order, raw

    def _component_checks(self, values, case, order, *, points=1):
        production, original, _children, _parents, _source, _inspection, _stock = values
        warehouse = production.picking_type_id.warehouse_id
        products = order.produce_line_ids.filtered(lambda move: move.product_id != production.product_id).product_id
        for product in products:
            for number in range(points):
                self.env['quality.point'].create({'title': 'AQC-C-TEST D component %s/%s' % (product.id, number),
                    'company_id': production.company_id.id, 'team_id': original.team_id.id,
                    'test_type_id': original.point_id.test_type_id.id, 'x_control_stage': 'in_process',
                    'visual_sample_control_required': True, 'product_ids': [Command.set(product.ids)],
                    'picking_type_ids': [Command.set(warehouse.int_type_id.ids)], 'operation_id': False})
        order.with_user(case.env.user).write({'quality_sort_inspector_id': case.env.uid})
        order.with_user(case.env.user).action_prepare_disassembly_component_checks()
        checks = order.sudo().quality_sort_check_ids.with_user(case.env.user)
        for check in checks:
            check.get_measurement_matrix_data()
        return checks

    def test_d_native_completion_keeps_assigned_inspector(self):
        values, case, executor, order, raw = self._ordinary_recovery()
        checks = self._component_checks(values, case, order)
        check = checks.filtered('quality_d_source_line_ids').ensure_one()
        inspector = check.user_id
        self.assertEqual(inspector, check.env.user)
        for vals in ({'user_id': executor.id, 'quality_state': 'pass'},
                     {'user_id': False}, {'user_id': inspector.id, 'point_id': False, 'quality_state': 'pass'}):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                check.write(vals)
        for sample in check.sample_ids:
            check.update_measurement_visual_result(sample.id, 'yes')
        check.action_complete_measurement_matrix()
        self.assertEqual(check.quality_state, 'pass')
        self.assertEqual(check.user_id, inspector)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            check.write({'quality_state': 'fail', 'user_id': inspector.id})

    def test_d_mixed_native_component_PASS_FAIL_scrap_and_reuse(self):
        values, case, executor, order, raw = self._ordinary_recovery()
        production, original, children, parents, _source, _inspection, stock = values
        checks = self._component_checks(values, case, order, points=2)
        for check in checks.filtered('quality_d_unit_ids'):
            self._unit_scan(check, parents[4:])
            check.do_pass()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.action_sort_disassembly_components()
        for check in checks.filtered('quality_d_source_line_ids'):
            self.assertFalse(check.quality_unit_identity_required)
            self.assertEqual(len(check.sample_ids), 2)
            for sample in check.sample_ids:
                check.update_measurement_visual_result(sample.id, 'no')
            check.do_fail()
        order.action_sort_disassembly_components()
        picking = order.quality_sort_picking_id
        self.assertEqual(picking.state, 'done')
        self.assertEqual(picking.move_line_ids, picking.move_ids.move_line_ids)
        self.assertEqual(parents[4].current_line_id.location_dest_id, stock)
        failed = picking.move_line_ids.filtered(lambda line: line.product_id == raw.product_id)
        self.assertEqual(failed.quantity, 2)
        self.assertEqual(failed.location_dest_id, production.picking_type_id.warehouse_id.quality_disassembly_defect_location_id)
        order.action_scrap_disassembly_components()
        scraps = order.quality_component_scrap_ids
        self.assertEqual(scraps.state, 'done')
        self.assertEqual(scraps.quality_d_source_line_id, failed)
        self.assertEqual(scraps.scrap_qty, 2)
        self.assertFalse(scraps.quality_d_unit_id)
        if 'stock_valuation_layer_ids' in scraps.move_ids._fields:
            self.assertAlmostEqual(sum(scraps.move_ids.sudo().stock_valuation_layer_ids.mapped('value')), -12)
        self.assertEqual(case.production_case_status, 'done')
        order.action_scrap_disassembly_components()
        order.action_sort_disassembly_components()
        self.assertEqual(order.quality_component_scrap_ids, scraps)
        self.assertEqual(original.quality_state, 'fail')
        next_mo, next_check, _q, _s = self._unit_order(input_units=parents[4:], quantity=1)
        next_check.action_prepare_unit_labels()
        next_units = next_mo.quality_unit_ids
        next_units.bind_consumed_parent(parents[4].code)
        self._unit_scan(next_check, next_units)
        next_check.do_pass()
        self.assertEqual(next_mo.quality_disposition_ids.released_qty, 1)
        self.assertEqual(next_units.parent_ids, parents[4:])
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)

    def test_d_continuation_recovers_original_actual_components_without_recovering_self(self):
        production, initial, children, parents, _source, inspection, stock = self._unit_disassembly_fixture(failed=False)
        continued, checks, _q, _s = self._unit_continue_order(production, children)
        for check in checks:
            check.action_prepare_unit_labels()
            self._unit_scan(check, children, failed=children[3:].ids)
            check.do_fail()
        source = continued.move_finished_ids.filtered(lambda move: move.product_id == continued.product_id).move_line_ids
        values, case, master, executor = self._draft((continued, checks, children, parents, source, inspection, stock))
        self._plan(case, children[3:4])
        self._approve(case, master, executor)
        order = self._unit_managed_disassembly(case, source, children[4:], executor)
        order.action_validate()
        recovered = order.produce_line_ids.filtered(lambda move: move.product_id != continued.product_id)
        self.assertEqual(recovered.move_line_ids.quality_unit_ids, parents[4:])
        self.assertEqual(recovered.origin_returned_move_id, production.move_raw_ids)
        self.assertFalse(recovered.filtered(lambda move: move.product_id == continued.product_id))
        self.assertEqual(children[3].state, 'scrapped')
        self.assertEqual(children[4].state, 'unbuilt')
        self.assertEqual(initial.quality_state, 'pass')
        self.assertEqual(checks.quality_state, 'fail')

    def test_d_mixed_MRB_requires_all_votes_for_same_plan_and_executor(self):
        values, case, master, _executor = self._draft()
        production, _check, children, _parents, source, _inspection, _stock = values
        first = self._stage_c_user('D mixed board executor %s' % production.id, [
            'quality_vataga.group_quality_board_approval', 'stock.group_stock_user', 'mrp.group_mrp_user'])
        second = self._stage_c_user('D mixed board voter %s' % production.id, ['quality_vataga.group_quality_board_approval'])
        category = self.env['approval.category'].create({'name': 'AQC-C-TEST mixed unanimous MRB',
            'company_id': production.company_id.id, 'approval_minimum': 2,
            'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True}) for user in first | second]})
        team = self.env['quality.alert.team'].create({'name': 'AQC-C-TEST D mixed MRB', 'quality_mrb_category_id': category.id})
        case.write({'team_id': team.id, 'approval_user_id': first.id})
        self._plan(case, children[3:4])
        case.with_user(master).action_send_for_board_approval()
        request = case.quality_mrb_request_id
        frozen = request.quality_mrb_snapshot
        request.with_user(first).action_approve()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            case.with_user(first).action_execute_board_quarantine()
        self.assertEqual(children[3:].mapped('state'), ['active', 'active'])
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._plan(case, children[4:])
        request.with_user(second).action_approve()
        case.with_user(first).action_execute_board_quarantine()
        self.assertEqual(children[3].state, 'scrapped')
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self._unit_managed_disassembly(case, source, children[4:], second)
        order = self._unit_managed_disassembly(case, source, children[4:], first)
        order.action_validate()
        self.assertEqual(children[4].state, 'unbuilt')
        self.assertEqual(request.quality_mrb_snapshot, frozen)

    def test_d_mass_material_PASS_released_and_identified_failed_component_scrapped(self):
        values, case, master, executor = self._draft()
        production, original, children, parents, source, _inspection, stock = values
        raw = self._actual_material(production, stock, mass=True, tracking='none')
        self._plan(case, children[3:4], [{'unit_id': unit.id, 'raw_line_id': raw.id, 'quantity': 2} for unit in children])
        self._approve(case, master, executor)
        order = self._unit_managed_disassembly(case, source, children[4:], executor)
        order.action_validate()
        checks = self._component_checks(values, case, order)
        for check in checks:
            if check.quality_d_source_line_ids:
                self.assertEqual(len(check.sample_ids), 1)
                self.assertFalse(check.lot_id)
                self.assertFalse(check.automatic_sample_lot_id)
                check.update_measurement_visual_result(check.sample_ids.id, 'yes')
                check.do_pass()
            else:
                self._unit_scan(check, parents[4:], failed=parents[4:].ids)
                check.do_fail()
        order.action_sort_disassembly_components()
        released = order.quality_sort_picking_id.move_line_ids.filtered(lambda line: line.product_id == raw.product_id)
        self.assertEqual((released.quantity, released.product_uom_id, released.lot_id, released.location_dest_id),
            (2, raw.product_uom_id, raw.lot_id, stock))
        order.action_scrap_disassembly_components()
        self.assertEqual(parents[4].state, 'scrapped')
        self.assertEqual(case.production_case_status, 'done')
        self.assertEqual(original.quality_state, 'fail')

    def test_d_transient_plan_rejects_unauthorized_case_and_foreign_source_before_read(self):
        values, case, master, executor = self._draft()
        production, _q, children, _parents, source, _inspection, stock = values
        raw = self._actual_material(production, stock)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['quality.disassembly.plan'].with_user(executor).create({'alert_id': case.id, 'reason': 'Unauthorized'})
        wizard = self.env['quality.disassembly.plan'].with_user(case.env.user).with_context(default_alert_id=case.id).create({
            'line_ids': [], 'reason': 'AQC-C-TEST transient scope guard'})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['quality.disassembly.plan.line'].with_user(case.env.user).create({
                'wizard_id': wizard.id, 'unit_id': children[4].id, 'raw_line_id': source.id, 'quantity': 1})
        line = self.env['quality.disassembly.plan.line'].with_user(case.env.user).create({
            'wizard_id': wizard.id, 'unit_id': children[4].id, 'raw_line_id': raw.id, 'quantity': 2})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            line.write({'raw_line_id': source.id})

    def test_d_same_material_multiple_lines_need_aggregate_stock_before_sorting(self):
        from ..models.production_disassembly_stock import disassembly_context
        values, case, master, executor = self._draft()
        production, _q, children, _parents, source, _inspection, stock = values
        raw = self._actual_material(production, stock, split=True)
        self.assertEqual(len(raw), 2)
        self._plan(case, children[3:4], [{'unit_id': unit.id, 'raw_line_id': line.id, 'quantity': 1}
            for unit in children for line in raw])
        self._approve(case, master, executor)
        order = self._unit_managed_disassembly(case, source, children[4:], executor)
        order.action_validate()
        recovered = order.produce_line_ids.move_line_ids.filtered(lambda line: line.product_id == raw.product_id)
        self.assertEqual((len(recovered), sum(recovered.mapped('quantity'))), (2, 2))
        # Local corruption simulation only: neither line alone detects this
        # shortage. The sum must be checked before any native sorting move.
        self.env['stock.quant'].with_context(disassembly_context(self.env))._update_available_quantity(
            raw.product_id, order.location_dest_id, -0.5, lot_id=raw.lot_id)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order._quality_sort_sources()
        self.assertFalse(order.quality_sort_picking_id)

    def test_d_one_raw_matrix_partial_PASS_FAIL_native_quantity_split(self):
        values, case, executor, order, raw = self._ordinary_recovery()
        checks = self._component_checks(values, case, order)
        for check in checks:
            if check.quality_d_unit_ids:
                self._unit_scan(check, values[3][4:])
                check.do_pass()
            else:
                samples = check.sample_ids.sorted('sample_number')
                check.update_measurement_visual_result(samples[0].id, 'yes')
                check.update_measurement_visual_result(samples[1].id, 'no')
                check.do_fail()
        order.action_sort_disassembly_components()
        picking = order.quality_sort_picking_id
        material = picking.move_line_ids.filtered(lambda line: line.product_id == raw.product_id)
        self.assertEqual((len(material), sum(material.mapped('quantity'))), (2, 2))
        self.assertEqual(material.filtered(lambda line: line.location_dest_id == values[-1]).quantity, 1)
        self.assertEqual(len(material.location_dest_id), 2)
        self.assertEqual(material.lot_id, raw.lot_id)
        self.assertFalse(material.quality_unit_ids)
        self.assertEqual(picking.move_line_ids, picking.move_ids.move_line_ids)
        order.action_scrap_disassembly_components()
        scraps = order.quality_component_scrap_ids
        self.assertEqual(scraps.scrap_qty, 1)
        self.assertEqual(scraps.product_id, raw.product_id)
        self.assertEqual(case.production_case_status, 'done')
        if 'stock_valuation_layer_ids' in scraps.move_ids._fields:
            self.assertAlmostEqual(sum(scraps.move_ids.sudo().stock_valuation_layer_ids.mapped('value')), -6)
        order.action_sort_disassembly_components()
        order.action_scrap_disassembly_components()
        self.assertEqual(order.quality_sort_picking_id, picking)
        self.assertEqual(order.quality_component_scrap_ids, scraps)
        self.assertEqual(values[1].quality_state, 'fail')
        # Prove ordinary recovered material is usable by a DIFFERENT native MO,
        # without a fabricated new receipt, unit identity or stock adjustment.
        next_mo = self.env['mrp.production'].create({'product_id': values[0].product_id.id,
            'product_qty': 1, 'product_uom_id': values[0].product_uom_id.id,
            'picking_type_id': values[0].picking_type_id.id})
        next_mo.action_confirm()
        consume = self.env['stock.move'].create({'name': 'AQC-C-TEST recovered raw reuse',
            'product_id': raw.product_id.id, 'product_uom': raw.product_id.uom_id.id, 'product_uom_qty': 1,
            'company_id': next_mo.company_id.id, 'location_id': values[-1].id,
            'location_dest_id': next_mo.production_location_id.id, 'raw_material_production_id': next_mo.id})
        consume._action_confirm(merge=False)
        consume._action_assign()
        self.assertEqual((len(consume.move_line_ids), consume.move_line_ids.lot_id), (1, raw.lot_id))
        consume.move_line_ids.write({'quantity': 1, 'picked': True})
        consume.picked = True
        consume._action_done()
        self.assertEqual((consume.state, consume.quantity, consume.raw_material_production_id), ('done', 1, next_mo))
        self.assertFalse(consume.move_line_ids.quality_unit_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(raw.product_id, values[-1], lot_id=raw.lot_id), 0)

    def test_d_multiple_partial_raw_QCP_without_IDs_hold_without_ordinal_matching(self):
        values, case, executor, order, raw = self._ordinary_recovery()
        checks = self._component_checks(values, case, order, points=2)
        for check in checks:
            if check.quality_d_unit_ids:
                self._unit_scan(check, values[3][4:])
                check.do_pass()
            else:
                samples = check.sample_ids.sorted('sample_number')
                for index, sample in enumerate(samples):
                    check.update_measurement_visual_result(sample.id, 'yes' if index == 0 else 'no')
                check.do_fail()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.action_sort_disassembly_components()
        self.assertFalse(order.quality_sort_picking_id)
        self.assertFalse(order.quality_component_scrap_ids)
        held = self.env['stock.quant']._get_available_quantity(raw.product_id, order.location_dest_id, lot_id=raw.lot_id)
        self.assertEqual(held, 2)
