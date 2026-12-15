import ast
import importlib
from types import SimpleNamespace
import unittest

from lxml import etree
from support import ROOT
from test_odoo_contracts import request_module

contracts = importlib.import_module('odoo.addons.approvals_purchase_vataga.project_contract')
links = importlib.import_module('odoo.addons.approvals_purchase_vataga.models.registry_purchase_links')
orders = importlib.import_module('odoo.addons.approvals_purchase_vataga.models.purchase_order')
lines = importlib.import_module('odoo.addons.approvals_purchase_vataga.models.purchase_order_line')


class TestV10Contracts(unittest.TestCase):
    def test_purchase_number_cache_tracks_both_native_and_reverse_order_names(self):
        dependencies = links.ApprovalProductLine._compute_vataga_purchase_documents._depends
        self.assertIn('purchase_order_line_id.order_id.name', dependencies)
        self.assertIn('approval_request_id.vataga_origin_purchase_order_ids.name', dependencies)

    def env(self, field=True, flag=True):
        value = SimpleNamespace(type='many2one', comodel_name='account.analytic.account',
            store=True, compute=None, readonly=False, domain="[('is_plan_project', '=', True)]", context={})
        class Env(dict):
            uid = 37
            context = {}
        return Env({'purchase.order': SimpleNamespace(_fields={'project_account_id': value} if field else {}),
                    'account.analytic.account': SimpleNamespace(_fields={'is_plan_project': object()} if flag else {})})

    def test_proven_erp_project_domain_is_used_without_guessing_studio(self):
        self.assertEqual(contracts.PROJECT_FIELD, 'project_account_id')
        self.assertEqual(contracts.project_spec(self.env())['domain'], [('is_plan_project', '=', True)])

    def test_missing_contract_or_plan_flag_disables_feature(self):
        self.assertIsNone(contracts.project_spec(self.env(field=False)))
        self.assertIsNone(contracts.project_spec(self.env(flag=False)))

    def test_wrong_comodel_or_readonly_source_is_not_accepted(self):
        for key, value in [('comodel_name','project.project'), ('readonly',True), ('store',False), ('compute','x')]:
            env = self.env()
            setattr(env['purchase.order']._fields['project_account_id'], key, value)
            self.assertIsNone(contracts.project_spec(env))

    def test_dynamic_unsupported_domain_does_not_become_unrestricted(self):
        env = self.env()
        env['purchase.order']._fields['project_account_id'].domain = "[('company_id', '=', unavailable_field)]"
        self.assertIsNone(contracts.project_spec(env))

    def test_only_message_removed_native_button_and_reference_remain(self):
        arch = etree.parse(str(ROOT/'views/purchase_order_views.xml'))
        self.assertFalse(arch.xpath('//div'))
        self.assertTrue(arch.xpath('//field[@name="vataga_approval_request_ids"]'))
        self.assertTrue(arch.xpath('//field[@name="vataga_approval_is_copy"]'))
        self.assertTrue(arch.xpath('//field[@name="vataga_can_duplicate_with_approval"]'))

    def test_project_chooser_is_optional_purchase_only_and_locked(self):
        arch = etree.parse(str(ROOT/'views/approval_request_views.xml'))
        node = arch.xpath('//field[@name="vataga_project_account_id"]')[0]
        self.assertEqual(node.get('readonly'), 'vataga_lines_locked')
        self.assertIn("approval_type != 'purchase'", node.get('invisible'))
        self.assertNotEqual(node.get('required'), '1')
        field = request_module.ApprovalRequest.vataga_project_account_id
        self.assertEqual(field.comodel_name, 'account.analytic.account')
        self.assertEqual(set(field.groups.split(',')),
                         {'analytic.group_analytic_accounting', 'purchase.group_purchase_manager'})
        self.assertIn('vataga_project_account_id', request_module.REQUEST_INPUT)

    def test_lineage_is_noncopy_readonly_and_not_a_native_fk(self):
        field = lines.PurchaseOrderLine.vataga_origin_approval_line_ids
        self.assertFalse(field.copy)
        self.assertTrue(field.readonly)
        self.assertEqual(field.comodel_name, 'approval.product.line')
        self.assertFalse(orders.PurchaseOrder.vataga_lineage_tracked.copy)
        source = (ROOT/'models/purchase_order_line.py').read_text(encoding='utf8')
        copy = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name=='copy_data')
        self.assertNotIn('purchase_order_line_id', ast.unparse(copy))

    def test_visible_projection_is_nonstored_user_contextual_and_json_not_exportable(self):
        cls = links.ApprovalProductLine
        self.assertFalse(cls.vataga_purchase_order_numbers.store)
        self.assertFalse(cls.vataga_purchase_order_numbers.compute_sudo)
        self.assertFalse(cls.vataga_purchase_documents.exportable)
        self.assertIn('allowed_company_ids', cls._compute_vataga_purchase_documents._depends_context)
        self.assertIn('vataga_purchase_registry', cls._compute_vataga_purchase_documents._depends_context)

    def test_new_registry_sql_never_uses_origin_text_or_elevates(self):
        source = (ROOT/'models/registry_purchase_links.py').read_text(encoding='utf8')
        self.assertNotIn('.sudo(', source)
        self.assertNotIn('o.origin', source)
        self.assertIn('sibling.product_id = a.product_id', source)
        self.assertIn('OR (NOT EXISTS (SELECT 1 FROM vataga_pol_approval_line_rel', source)

    def test_widget_passes_specific_order_to_server_and_keeps_one_cell(self):
        arch = etree.parse(str(ROOT/'static/src/registry_cells.xml'))
        template = arch.xpath('//t[@t-name="approvals_purchase_vataga.PurchaseOrdersLink"]')[0]
        self.assertTrue(template.xpath('.//t[@t-foreach]'))
        self.assertEqual(len(template.xpath('.//a')),1)
        js = (ROOT/'static/src/registry_cells.js').read_text(encoding='utf8')
        self.assertIn("'action_vataga_open_purchase_document', [[this.props.record.resId], orderId]",js)

    def test_production_diagnostic_is_native_safe_eval_readonly_and_has_no_pii_reads(self):
        from odoo.tools.safe_eval import test_expr, _SAFE_OPCODES
        script = (ROOT/'scripts/production_v10_diagnostic.py').read_text(encoding='utf8')
        test_expr(script, _SAFE_OPCODES, mode='exec')
        tree = ast.parse(script)
        for node in ast.walk(tree):
            self.assertNotIsInstance(node,(ast.Import,ast.ImportFrom))
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute):
                self.assertNotIn(node.func.attr,{'sudo','create','write','unlink','execute','commit','rollback','log'})
        self.assertNotIn("env['approval.request']",script)
        self.assertIn('raise UserError',script)
