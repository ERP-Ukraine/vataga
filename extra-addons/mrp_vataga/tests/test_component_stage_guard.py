from odoo import Command
from odoo.exceptions import UserError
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
