from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase, new_test_user


@tagged('post_install', '-at_install')
class TestOcaAcceptance(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, test_stock_no_negative=True))
        cls.product = cls.env['product.product'].create({'name': 'OCA acceptance component', 'type': 'product'})
        cls.stock = cls.env.ref('stock.stock_location_stock')
        cls.dest = cls.env['stock.location'].create({'name': 'OCA acceptance target', 'usage': 'internal'})
        cls.customer = cls.env.ref('stock.stock_location_customers')
        cls.supplier = cls.env.ref('stock.stock_location_suppliers')
        cls.rule = cls.env['auditlog.rule'].search([('model_model', '=', 'product.template')])
        cls.user = new_test_user(cls.env, login='oca_acceptance_user', groups='stock.group_stock_manager,mrp.group_mrp_user')

    def logs(self, model, record_id, method=None):
        domain = [('model_model', '=', model), ('res_id', '=', record_id)]
        if method:
            domain.append(('method', '=', method))
        return self.env['auditlog.log'].search(domain, order='id desc')

    def move(self, source, destination, qty=1, product=None, lot=None):
        product = product or self.product
        move = self.env['stock.move'].create({
            'name': 'OCA acceptance move', 'product_id': product.id,
            'product_uom_qty': qty, 'product_uom': product.uom_id.id,
            'location_id': source.id, 'location_dest_id': destination.id,
        })
        move._action_confirm()
        move._action_assign()
        if lot:
            move.move_line_ids.unlink()
            self.env['stock.move.line'].create({
                'move_id': move.id, 'product_id': product.id, 'product_uom_id': product.uom_id.id,
                'location_id': source.id, 'location_dest_id': destination.id,
                'quantity': qty, 'lot_id': lot.id,
            })
        else:
            move.quantity = qty
        move.picked = True
        move._action_done()
        self.assertEqual(move.state, 'done')
        return move

    def quantity(self, product=None, location=None):
        return sum(self.env['stock.quant'].search([
            ('product_id', '=', (product or self.product).id),
            ('location_id', '=', (location or self.stock).id),
        ]).mapped('quantity'))

    def test_crud_clear_archive_and_unlink(self):
        template = self.env['product.template'].create({'name': 'OCA CRUD', 'default_code': 'OLD', 'list_price': 12})
        self.assertTrue(self.logs(template._name, template.id, 'create'))
        template.write({'default_code': 'NEW', 'list_price': 24})
        log = self.logs(template._name, template.id, 'write')[:1]
        line = log.line_ids.filtered(lambda row: row.field_name == 'default_code')
        self.assertEqual((line.old_value, line.new_value), ('OLD', 'NEW'))
        template.default_code = False
        line = self.logs(template._name, template.id, 'write')[:1].line_ids.filtered(lambda row: row.field_name == 'default_code')
        self.assertEqual(line.old_value, 'NEW')
        self.assertIn(line.new_value, (False, 'False', ''))
        template.active = False
        self.assertTrue(self.logs(template._name, template.id, 'write')[:1].line_ids.filtered(lambda row: row.field_name == 'active'))
        record_id = template.id
        template.unlink()
        self.assertEqual(self.logs('product.template', record_id, 'unlink')[:1].name, 'OCA CRUD')
        self.assertTrue(self.logs('product.template', record_id, 'unlink')[:1].line_ids)

    def test_no_read_logs(self):
        before = len(self.logs('product.template', self.product.product_tmpl_id.id))
        self.product.product_tmpl_id.read(['name', 'default_code'])
        self.assertEqual(len(self.logs('product.template', self.product.product_tmpl_id.id)), before)

    def test_rollback_removes_audit_events(self):
        before = self.env['auditlog.log'].search_count([])
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.env['product.template'].create({'name': 'OCA rollback'})
            raise ValidationError('rollback transaction')
        self.assertEqual(self.env['auditlog.log'].search_count([]), before)

    def test_serial_number_transfer(self):
        self.product.tracking = 'serial'
        serial = self.env['stock.lot'].create({'name': 'OCA-SERIAL-001', 'product_id': self.product.id, 'company_id': self.env.company.id})
        self.move(self.supplier, self.stock, lot=serial)
        self.move(self.stock, self.dest, lot=serial)
        self.assertEqual(self.quantity(location=self.dest), 1)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.move(self.stock, self.customer, lot=serial)

    def test_inventory_positive_adjustment(self):
        quant = self.env['stock.quant'].create({'product_id': self.product.id, 'location_id': self.stock.id})
        quant.inventory_quantity = 4
        quant.action_apply_inventory()
        self.assertEqual(self.quantity(), 4)

    def test_partial_production_backorder_and_unbuild(self):
        finished = self.env['product.product'].create({'name': 'OCA partial finished', 'type': 'product'})
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': finished.product_tmpl_id.id,
            'bom_line_ids': [Command.create({'product_id': self.product.id, 'product_qty': 1})],
        })
        self.move(self.supplier, self.stock, 2)
        production = self.env['mrp.production'].create({
            'product_id': finished.id, 'product_qty': 2, 'bom_id': bom.id,
            'location_src_id': self.stock.id, 'location_dest_id': self.stock.id,
        })
        production.action_confirm()
        production.action_assign()
        production.qty_producing = 1
        production._set_qty_producing()
        production.move_raw_ids.picked = True
        action = production.button_mark_done()
        self.assertEqual(action['res_model'], 'mrp.production.backorder')
        wizard = self.env[action['res_model']].with_context(action['context']).create({})
        wizard.mrp_production_backorder_line_ids.to_backorder = True
        wizard.action_backorder()
        self.assertEqual(production.state, 'done')
        self.assertEqual(self.quantity(finished), 1)
        backorder = production.procurement_group_id.mrp_production_ids - production
        self.assertEqual(len(backorder), 1)
        backorder.action_cancel()
        unbuild = self.env['mrp.unbuild'].create({
            'product_id': finished.id, 'product_qty': 1, 'bom_id': bom.id, 'mo_id': production.id,
            'location_id': self.stock.id, 'location_dest_id': self.stock.id,
        })
        unbuild.action_unbuild()
        self.assertEqual(unbuild.state, 'done')
        self.assertEqual(self.quantity(finished), 0)
        self.assertEqual(self.quantity(), 2)

    def test_user_attribution_and_log_access(self):
        template = self.env['product.template'].with_user(self.user).create({'name': 'OCA normal user'})
        template.default_code = 'USER'
        self.assertEqual(self.logs(template._name, template.id, 'write')[:1].user_id, self.user)
        with self.assertRaises(AccessError):
            self.env['auditlog.log'].with_user(self.user).search([])

    def test_secret_fields_filtered_in_both_paths(self):
        users_model = self.env['ir.model']._get_id('res.users')
        self.assertFalse(self.rule._get_field(users_model, 'password'))
        self.assertNotIn('password', self.rule.get_auditlog_fields(self.env['res.users']))
        self.assertNotIn('image_1920', self.rule.get_auditlog_fields(self.env['product.template']))

    def test_3702_unrelated_automation_create_write_unlink(self):
        auto = self.env['base.automation'].create({
            'name': 'OCA unrelated automation', 'model_id': self.env['ir.model']._get_id('res.partner'),
            'trigger': 'on_create_or_write',
        })
        for action in (lambda: None, lambda: auto.write({'name': 'OCA renamed'}), lambda: auto.unlink()):
            action()
            before = len(self.logs('product.template', self.product.product_tmpl_id.id, 'write'))
            self.product.product_tmpl_id.default_code = 'AFTER-' + str(before)
            self.assertEqual(len(self.logs('product.template', self.product.product_tmpl_id.id, 'write')), before + 1)

    def test_automation_on_audited_model_and_repeated_hooks(self):
        model_id = self.env['ir.model']._get_id('product.template')
        action = self.env['ir.actions.server'].create({
            'name': 'OCA set code', 'model_id': model_id, 'state': 'code',
            'code': "records.write({'default_code': 'AUTOMATED'})",
        })
        self.env['base.automation'].create({
            'name': 'OCA audited automation', 'model_id': model_id, 'trigger': 'on_create',
            'action_server_ids': [Command.link(action.id)],
        })
        for _ in range(2):
            self.env['base.automation']._register_hook()
            self.env['auditlog.rule']._register_hook()
        template = self.env['product.template'].create({'name': 'OCA automated product'})
        self.assertEqual(template.default_code, 'AUTOMATED')
        self.assertTrue(self.logs(template._name, template.id, 'create'))
        self.assertTrue(self.logs(template._name, template.id, 'write').line_ids.filtered(lambda row: row.field_name == 'default_code'))

    def test_receipt_delivery_internal_and_return(self):
        self.move(self.supplier, self.stock, 10)
        self.move(self.stock, self.customer, 2)
        move = self.move(self.stock, self.dest, 3)
        self.assertTrue(self.logs('stock.move', move.id))
        self.move(self.dest, self.stock, 1)
        self.move(self.customer, self.stock, 1)
        self.assertEqual(self.quantity(), 7)

    def test_blocked_delivery_has_no_partial_stock_or_logs(self):
        self.move(self.supplier, self.stock, 2)
        before = self.env['auditlog.log'].search_count([])
        with self.assertRaisesRegex(ValidationError, 'OCA acceptance component'), self.env.cr.savepoint():
            self.move(self.stock, self.customer, 3)
        self.assertEqual(self.quantity(), 2)
        self.assertEqual(self.env['auditlog.log'].search_count([]), before)

    def test_blocked_internal_transfer(self):
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.move(self.stock, self.dest)
        self.assertEqual(self.quantity(), 0)
        self.assertEqual(self.quantity(location=self.dest), 0)

    def test_product_exception(self):
        self.product.allow_negative_stock = True
        self.move(self.stock, self.customer)
        self.assertEqual(self.quantity(), -1)

    def test_category_exception_does_not_inherit(self):
        category = self.env['product.category'].create({'name': 'OCA parent', 'allow_negative_stock': True})
        child = self.env['product.category'].create({'name': 'OCA child', 'parent_id': category.id})
        self.product.categ_id = child
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.move(self.stock, self.customer)
        self.product.categ_id = category
        self.move(self.stock, self.customer)
        self.assertEqual(self.quantity(), -1)

    def test_location_exception(self):
        self.dest.allow_negative_stock = True
        self.move(self.dest, self.customer)
        self.assertEqual(self.quantity(location=self.dest), -1)

    def test_consumable_is_exempt(self):
        self.product.type = 'consu'
        self.move(self.stock, self.customer)

    def test_transit_is_protected(self):
        self.dest.usage = 'transit'
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.move(self.dest, self.stock)

    def test_lot_shortage_is_blocked(self):
        self.product.tracking = 'lot'
        lot = self.env['stock.lot'].create({'name': 'OCA-LOT', 'product_id': self.product.id, 'company_id': self.env.company.id})
        self.move(self.supplier, self.stock, 2, lot=lot)
        with self.assertRaisesRegex(ValidationError, 'OCA-LOT'), self.env.cr.savepoint():
            self.move(self.stock, self.customer, 3, lot=lot)

    def test_inventory_negative_is_blocked(self):
        quant = self.env['stock.quant'].create({'product_id': self.product.id, 'location_id': self.stock.id})
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            quant.write({'inventory_quantity': -1})
            quant.action_apply_inventory()

    def test_manufacturing_completion_and_shortage(self):
        finished = self.env['product.product'].create({'name': 'OCA finished', 'type': 'product'})
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': finished.product_tmpl_id.id, 'product_qty': 1,
            'bom_line_ids': [Command.create({'product_id': self.product.id, 'product_qty': 2})],
        })
        def order():
            production = self.env['mrp.production'].create({
                'product_id': finished.id, 'product_qty': 1, 'bom_id': bom.id,
                'location_src_id': self.stock.id, 'location_dest_id': self.stock.id,
            })
            production.action_confirm()
            production.action_assign()
            production.qty_producing = 1
            production._set_qty_producing()
            production.move_raw_ids.picked = True
            return production
        self.move(self.supplier, self.stock, 2)
        production = order()
        production.button_mark_done()
        self.assertEqual(production.state, 'done')
        self.assertEqual(self.quantity(), 0)
        self.assertEqual(self.quantity(finished), 1)
        production = order()
        before = self.env['auditlog.log'].search_count([])
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            production.button_mark_done()
        self.assertNotEqual(production.state, 'done')
        self.assertEqual(self.quantity(), 0)
        self.assertEqual(self.env['auditlog.log'].search_count([]), before)
