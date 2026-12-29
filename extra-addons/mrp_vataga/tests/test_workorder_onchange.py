from odoo import Command
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install', 'native_simplification')
class TestWorkorderOnchange(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id = [Command.link(cls.env.ref('mrp.group_mrp_routings').id)]
        cls.product = cls.env['product.product'].create({'name': 'Native WO regression', 'type': 'product'})
        cls.center = cls.env['mrp.workcenter'].create({'name': 'Native WO regression center'})
        cls.bom = cls.env['mrp.bom'].create({'product_tmpl_id': cls.product.product_tmpl_id.id,
            'product_qty': 1, 'operation_ids': [Command.create({'name': name, 'workcenter_id': cls.center.id})
                for name in ('Нарізання', 'Свердління')]})

    def test_repeated_quantity_onchange_keeps_two_workorders(self):
        production = self.env['mrp.production'].create({'product_id': self.product.id, 'product_qty': 100, 'bom_id': False})
        with Form(production) as form:
            form.bom_id = self.bom
            for quantity in (100, 200, 100):
                form.product_qty = quantity
                self.assertEqual(len(form.workorder_ids), 2)
        self.assertEqual(len(production.workorder_ids), 2)
        self.assertEqual(set(production.workorder_ids.operation_id.ids), set(self.bom.operation_ids.ids))

    def test_manual_draft_operation_survives_quantity_onchange(self):
        production = self.env['mrp.production'].create({'product_id': self.product.id, 'product_qty': 3, 'bom_id': self.bom.id})
        with Form(production) as form:
            with form.workorder_ids.new() as line:
                line.name = 'Ручна доопрацювання'
                line.workcenter_id = self.center
            form.product_qty = 5
            self.assertEqual(len(form.workorder_ids), 3)
        self.assertEqual(len(production.workorder_ids.filtered(lambda wo: not wo.operation_id)), 1)

    def test_missing_bom_selection_preserves_existing_procurement_demand(self):
        production = self.env['mrp.production'].create({'product_id': self.product.id, 'product_qty': 100, 'bom_id': False})
        self.env['stock.move'].create({'name': 'Upstream demand', 'product_id': self.product.id,
            'product_uom_qty': 100, 'product_uom': self.product.uom_id.id,
            'location_id': self.env.ref('stock.stock_location_stock').id,
            'location_dest_id': self.env.ref('stock.stock_location_customers').id,
            'created_production_id': production.id})
        with Form(production) as form:
            form.bom_id = self.bom
            self.assertEqual(form.product_qty, 100)

    def test_new_ordinary_order_still_uses_bom_reference_quantity(self):
        with Form(self.env['mrp.production']) as form:
            form.product_id = self.product
            self.assertEqual(form.product_qty, self.bom.product_qty)

    def test_missing_bom_does_not_overwrite_quantity_edited_in_the_same_form(self):
        production = self.env['mrp.production'].create({'product_id': self.product.id, 'product_qty': 100, 'bom_id': False})
        self.env['stock.move'].create({'name': 'Existing procurement demand', 'product_id': self.product.id,
            'product_uom_qty': 100, 'product_uom': self.product.uom_id.id,
            'location_id': self.env.ref('stock.stock_location_stock').id,
            'location_dest_id': self.env.ref('stock.stock_location_customers').id, 'created_production_id': production.id})
        with Form(production) as form:
            form.product_qty = 150
            form.bom_id = self.bom
            self.assertEqual(form.product_qty, 150)
