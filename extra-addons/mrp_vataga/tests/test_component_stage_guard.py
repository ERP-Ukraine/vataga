from types import SimpleNamespace

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import new_test_user
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestComponentStageGuard(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.component, cls.product = cls.env['product.product'].create([
            {'name': 'Stage guard component', 'type': 'product'},
            {'name': 'Stage guard lot output', 'type': 'product', 'tracking': 'lot'},
        ])
        cls.center = cls.env['mrp.workcenter'].create({'name': 'Stage guard isolated center'})
        cls.bom = cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.product.product_tmpl_id.id, 'product_qty': 1,
            'bom_line_ids': [Command.create({'product_id': cls.component.id, 'product_qty': 1})],
            'operation_ids': [Command.create({'name': name, 'workcenter_id': cls.center.id, 'sequence': seq})
                              for seq, name in [(10, 'Preparation'), (20, 'Assembly')]],
        })
        cls.production = cls.env['mrp.production'].create({
            'product_id': cls.product.id, 'product_qty': 100, 'bom_id': cls.bom.id})
        cls.env['stock.quant']._update_available_quantity(cls.component, cls.production.location_src_id, 80)
        cls.production.action_confirm()
        cls.first, cls.last = cls.production.workorder_ids.sorted('id')

    def test_native_start_does_not_inflate_reservations(self):
        move = self.production.move_raw_ids
        self.assertEqual(move.quantity, 80)
        self.first.button_start()
        self.assertEqual(move.quantity, 80)
        self.assertFalse(move.picked)
        self.assertFalse(self.production.lot_producing_id)

    def test_components_due_at_last_stage_and_partial_quantity(self):
        self.production._vataga_check_component_availability(100, workorder=self.first)
        with self.assertRaises(UserError):
            self.production._vataga_check_component_availability(100, workorder=self.last)
        self.production._vataga_check_component_availability(80, workorder=self.last)
        self.assertFalse(self.first._vataga_requires_finished_lot())
        self.assertTrue(self.last._vataga_requires_finished_lot())

    def test_shop_floor_lot_flag_follows_the_server(self):
        for workorder in (self.first, self.last):
            self.assertEqual(workorder.vataga_requires_finished_lot,
                             workorder._vataga_requires_finished_lot())

    def test_lot_flag_with_installed_check_fields(self):
        workorder = self.env['mrp.workorder'].new({'is_last_unfinished_wo': False})
        if 'check_ids' not in workorder._fields:
            self.assertFalse(workorder.vataga_requires_finished_lot)
            return
        check = self.env['quality.check'].new({})
        workorder.check_ids = check
        self.assertFalse(workorder.vataga_requires_finished_lot)
        if 'measurement_matrix_required' not in check._fields:
            return
        check.measurement_matrix_required = True
        if 'x_control_stage' in check._fields:
            check.x_control_stage = 'in_process'
        self.assertTrue(workorder.vataga_requires_finished_lot)
        if 'x_control_stage' in check._fields:
            check.x_control_stage = 'final'
            self.assertFalse(workorder.vataga_requires_finished_lot)

    def test_optional_quality_schemas_on_intermediate_operations(self):
        # A single Odoo registry cannot install .24 and .144 simultaneously.
        # Simulate only the optional fields; execute the actual decision method.
        requires_lot = type(self.first)._vataga_requires_finished_lot

        def required(*checks, last=False):
            fields = {'check_ids'} if checks else set()
            wo = SimpleNamespace(ensure_one=lambda: None, _fields=fields, is_last_unfinished_wo=last)
            if checks:
                wo.check_ids = [SimpleNamespace(_fields=values, **values) for values in checks]
            return requires_lot(wo)

        self.assertFalse(required())  # No quality integration.
        self.assertFalse(required({}))  # Native Enterprise check only.
        self.assertTrue(required(last=True))
        legacy = {'measurement_matrix_required': True}
        self.assertTrue(required(legacy))  # .24: no stage field.
        self.assertFalse(required({'measurement_matrix_required': False}))
        final = dict(legacy, x_control_stage='final')
        self.assertFalse(required(final))
        self.assertFalse(required(dict(legacy, x_control_stage='incoming')))
        self.assertTrue(required(final, dict(legacy, x_control_stage='in_process')))
        self.assertTrue(required(final, last=True))

    def test_readonly_shortage_explanation_uses_same_guard_and_posts_nothing(self):
        before = self.production.move_raw_ids.read(['quantity', 'picked', 'state'])
        details = []
        self.assertFalse(self.production._vataga_check_component_availability(100,
            workorder=self.last, lock=False, raise_on_shortage=False, shortage_details=details))
        self.assertTrue(details)
        self.assertIn(self.component.display_name, details[0])
        self.assertIn('100', details[0])
        self.assertIn('80', details[0])
        self.assertTrue(self.production._vataga_check_component_availability(80,
            workorder=self.last, lock=False, raise_on_shortage=False))
        self.assertEqual(self.production.move_raw_ids.read(['quantity', 'picked', 'state']), before)
        self.assertFalse(self.last.time_ids)

    def test_inflated_own_reservation_does_not_count_as_physical_stock(self):
        self.production.move_raw_ids._set_quantity_done(100)
        with self.assertRaises(UserError):
            self.production._vataga_check_component_availability(100, workorder=self.last)
        self.production._vataga_check_component_availability(80, workorder=self.last)

    def test_full_supply_and_no_posting(self):
        self.env['stock.quant']._update_available_quantity(self.component, self.production.location_src_id, 20)
        self.production._vataga_check_component_availability(100, workorder=self.last)
        self.assertTrue(all(move.state != 'done' for move in self.production.move_raw_ids))

    def test_unfinished_mto_supply_is_not_replaced_by_unrelated_stock(self):
        self.production.move_raw_ids.procure_method = 'make_to_order'
        with self.assertRaises(UserError):
            self.production._vataga_check_component_availability(1, workorder=self.last)

    def test_queue_uses_current_stage_and_native_dependencies(self):
        self.assertEqual(self.first.vataga_dispatch_state, 'ready')
        self.assertEqual(self.last.vataga_dispatch_state, 'pending')
        self.first.button_finish()
        self.last.invalidate_recordset(['vataga_dispatch_state'])
        self.assertEqual(self.last.vataga_dispatch_state, 'waiting')
        found = self.env['mrp.workorder'].with_context(vataga_dispatch_scope_domain=[
            ('production_id', '=', self.production.id)]).search([('vataga_dispatch_state', '=', 'ready')])
        self.assertNotIn(self.last, found)

    def test_enterprise_quality_start_preserves_component_guard(self):
        before = self.production.move_raw_ids.read(['quantity', 'picked'])
        self.first.button_start(bypass=True)
        self.assertEqual(self.first.state, 'progress')
        self.assertEqual(self.production.move_raw_ids.read(['quantity', 'picked']), before)
        self.first.button_finish()
        with self.assertRaises(UserError):
            self.last.button_start(bypass=True)
        self.assertFalse(self.last.time_ids)

    def test_server_start_refuses_shortage_without_creating_time_or_reserve(self):
        self.first.button_finish()
        before = self.production.move_raw_ids.read(['quantity', 'picked'])
        with self.assertRaises(UserError):
            self.last.button_start()
        self.assertFalse(self.last.time_ids)
        self.assertEqual(self.production.move_raw_ids.read(['quantity', 'picked']), before)

    def test_partial_quantity_can_start_and_stop_after_stock_changes(self):
        self.first.button_finish()
        self.production.qty_producing = 80
        self.last.button_start()
        self.env['stock.quant']._update_available_quantity(self.component, self.production.location_src_id, -1)
        self.last.button_pending()
        self.assertFalse(self.last.time_ids.filtered(lambda line: not line.date_end))
        self.last.invalidate_recordset(['vataga_dispatch_state'])
        self.assertEqual(self.last.vataga_dispatch_state, 'waiting')

    def test_supplied_materials_become_ready_without_custom_reserve_repair(self):
        self.first.button_finish()
        self.env['stock.quant']._update_available_quantity(self.component, self.production.location_src_id, 20)
        self.last.invalidate_recordset(['vataga_dispatch_state'])
        self.assertEqual(self.last.vataga_dispatch_state, 'ready')
        self.assertEqual(self.production.move_raw_ids.quantity, 80, 'readiness never forces reserves to 100')

    def test_scoped_operator_search_and_minimal_data_for_manufacturing_user(self):
        first, second, outsider = self.env['hr.employee'].create([
            {'name': name, 'company_id': self.env.company.id}
            for name in ['Guard Olena First', 'Guard Ivan Second', 'Guard Outsider']])
        self.center.employee_ids = [Command.set((first | second).ids)]
        user = new_test_user(self.env, login='guard_operator', groups='mrp.group_mrp_user')
        result = self.env['mrp.workcenter'].with_user(user).get_shop_floor_operators(self.center.id, 'olena first')
        self.assertEqual(result['employees'], [{'id': first.id, 'name': first.name}])
        all_rows = self.env['mrp.workcenter'].with_user(user).get_shop_floor_operators(self.center.id)['employees']
        self.assertEqual({row['id'] for row in all_rows}, {first.id, second.id})
        self.assertTrue(all(set(row) == {'id', 'name'} for row in all_rows))
        self.assertNotIn(outsider.id, {row['id'] for row in all_rows})
        restricted = new_test_user(self.env, login='guard_non_mrp', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.env['mrp.workcenter'].with_user(restricted).get_shop_floor_operators(self.center.id)

    def test_unconfigured_operator_list_is_empty_and_explained(self):
        result = self.center.get_shop_floor_operators(self.center.id)
        self.assertEqual(result['employees'], [])
        self.assertIn('Дозволені співробітники', result['message'])

    def test_components_use_actual_move_product_and_no_cost_fields(self):
        actual = self.env['product.product'].create({'name': 'Actual selected analogue', 'type': 'product'})
        self.production.move_raw_ids.product_id = actual
        action = self.first.action_shop_floor_components()
        rows = self.env['stock.move'].search(action['domain'])
        self.assertEqual(rows.product_id, actual)
        self.assertFalse(action['context']['edit'])
        view = self.env['ir.ui.view'].browse(action['views'][0][0])
        self.assertNotIn('price_unit', view.arch_db)
        self.assertNotIn('cost', view.arch_db)

    def test_closed_production_operations_remain_searchable_and_counted(self):
        finished = self.env['mrp.production'].create({
            'product_id': self.component.id, 'product_qty': 1,
            'workorder_ids': [Command.create({'name': name, 'workcenter_id': self.center.id})
                              for name in ['Closed preparation', 'Closed assembly']],
        })
        finished.action_confirm()
        finished.workorder_ids.button_finish()
        finished.qty_producing = 1
        finished.button_mark_done()
        self.assertEqual(finished.state, 'done')
        scoped = self.env['mrp.workorder'].with_context(vataga_dispatch_scope_domain=[
            ('production_id', '=', finished.id)])
        domain = [('production_id', '=', finished.id), ('vataga_dispatch_state', '=', 'done')]
        self.assertEqual(scoped.search(domain), finished.workorder_ids)
        groups = scoped.read_group(domain, ['workcenter_id'], ['workcenter_id'])
        self.assertEqual(sum(group['workcenter_id_count'] for group in groups), 2)
        self.assertFalse(scoped.search([('production_id', '=', finished.id),
                                       ('vataga_dispatch_state', '!=', 'done')]))

    def test_cancelled_and_mixed_dispatch_filters_preserve_native_scope(self):
        cancelled = self.production.copy()
        cancelled.action_confirm()
        cancelled.action_cancel()
        scope = [('production_id', 'in', (cancelled | self.production).ids)]
        scoped = self.env['mrp.workorder'].with_context(vataga_dispatch_scope_domain=scope)
        self.assertEqual(scoped.search(scope + [('vataga_dispatch_state', '=', 'cancel')]),
                         cancelled.workorder_ids)
        mixed = scoped.search(scope + [('vataga_dispatch_state', 'in', ['cancel', 'ready'])])
        self.assertEqual(set(mixed.ids), set((cancelled.workorder_ids | self.first).ids))
        self.assertEqual(scoped.search(scope + [('vataga_dispatch_state', 'not in', ['cancel', 'ready'])]),
                         self.last)
