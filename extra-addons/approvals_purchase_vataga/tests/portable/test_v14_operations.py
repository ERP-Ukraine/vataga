"""Policy/SQL/UI contracts only; not an Enterprise workflow simulation."""
from datetime import date, datetime
import importlib
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lxml import etree

from support import ROOT, PACKAGE
from test_odoo_contracts import AccessError, UserError, line_module
from odoo.tools import SQL
from odoo.tools.query import Query
from odoo.tools.safe_eval import test_expr, _SAFE_OPCODES
from odoo import api
from odoo.models import BaseModel

policy = importlib.import_module(PACKAGE + '.progress_policy')
operations = importlib.import_module('odoo.addons.approvals_purchase_vataga.models.line_operations')
requests = importlib.import_module('odoo.addons.approvals_purchase_vataga.models.request_operations')
progress = importlib.import_module('odoo.addons.approvals_purchase_vataga.models.registry_progress')


class TestProgressPolicy(unittest.TestCase):
    def test_native_fields_get_exposes_projection_sorting_without_custom_view_context(self):
        names = (*progress.PROGRESS_FIELDS, 'description')
        for context, attributes in [({}, None), ({'vataga_purchase_registry': True}, None),
                                     ({'vataga_purchase_registry': True}, ['sortable']),
                                     ({'vataga_purchase_registry': True}, ['string'])]:
            model = progress.ApprovalProductLine(SimpleNamespace(context=context), (), ())
            baseline = {name: ({'sortable': False} if attributes != ['string'] else {'string': name})
                        for name in names}
            with patch.object(BaseModel, 'fields_get', return_value=baseline):
                result = model.fields_get(names, attributes)
            for name in progress.PROGRESS_FIELDS:
                if attributes == ['string']:
                    self.assertNotIn('sortable', result[name])
                else:
                    self.assertTrue(result[name]['sortable'])
            self.assertEqual(result['description'], baseline['description'])

    def test_real_odoo_cache_keys_for_all_scalar_progress_fields(self):
        dependencies = progress.ApprovalProductLine._compute_vataga_progress._depends_context
        for name in progress.PROGRESS_FIELDS:
            field = getattr(progress.ApprovalProductLine, name)
            keys = []
            for active in (True, False):
                env = SimpleNamespace(_cache_key={}, uid=64, su=False,
                    company=SimpleNamespace(id=1),
                    context={'active_test': active, 'allowed_company_ids': [1], 'vataga_purchase_registry': True},
                    registry=SimpleNamespace(field_depends_context={field: dependencies}))
                keys.append(api.Environment.cache_key(env, field))
            self.assertEqual(keys[0], keys[1], name)

    def test_no_orders_have_no_status(self):
        self.assertFalse(policy.payment_summary([], has_orders=False))
        self.assertFalse(policy.receipt_summary([]))

    def test_receipt_uses_net_quantities_and_multiple_live_orders(self):
        for items, expected in [
                ([('purchase', 0, -1)], 'pending'),
                ([('purchase', 1, -1)], 'partial'),
                ([('purchase', 1, 0)], 'full'),
                ([('purchase', 1, 1)], 'full'),
                ([('purchase', 1, 0), ('purchase', 0, -1)], 'partial'),
                ([('purchase', 0, -1), ('cancel', 1, 0)], 'pending'),
                ([('cancel', 0, -1)], 'cancel'),
                ([('purchase', -1, -1)], 'pending')]:
            with self.subTest(items=items):
                self.assertEqual(policy.receipt_summary(items), expected)

    def test_payment_aggregates_native_states_without_mixing_currencies(self):
        for states, expected in [([], 'not_invoiced'), (['paid'], 'paid'),
                (['not_paid'], 'not_paid'), (['partial'], 'partial'),
                (['in_payment'], 'in_payment'), (['reversed'], 'reversed'),
                (['paid', 'not_paid'], 'partial'), (['paid', 'not_invoiced'], 'partial'),
                (['paid', 'reversed'], 'paid'), (['in_payment', 'not_paid'], 'partial')]:
            with self.subTest(states=states):
                self.assertEqual(policy.payment_summary(states, has_orders=True), expected)
        self.assertEqual(policy.payment_summary([], has_orders=True, all_cancelled=True), 'cancel')
        self.assertEqual(policy.payment_summary(['paid'], has_orders=True, all_cancelled=True), 'paid')

    def test_progress_sql_supports_real_odoo_query_and_reuses_one_projection(self):
        calls = []
        projection = SimpleNamespace(_vataga_progress_rows=lambda: calls.append(True) or {
            18: ('paid', 'partial', datetime(2026, 12, 18, 9), date(2026, 12, 17)),
            19: (False, 'pending', False, False)})
        query = Query(None, 'approval_product_line')
        for name in progress.PROGRESS_FIELDS:
            column = progress.ApprovalProductLine._field_to_sql(projection, 'approval_product_line', name, query)
            self.assertIn(name, column.code)
        self.assertEqual(calls, [True])
        self.assertEqual(len(query._joins), 1)
        sql = query.select(SQL.identifier('approval_product_line', 'id'))
        self.assertIn('::timestamp', sql.code)
        self.assertIn('::date', sql.code)
        self.assertIn(None, sql.params)

    def test_empty_progress_query_is_typed_and_one_row_per_source(self):
        obj = SimpleNamespace(_vataga_progress_rows=lambda: {})
        query = Query(None, 'approval_product_line')
        progress.ApprovalProductLine._field_to_sql(obj, 'approval_product_line', 'vataga_payment_date', query)
        self.assertIn('NULL::date', query.select().code)


class TestMetadataPolicy(unittest.TestCase):
    def test_empty_supplier_from_new_inline_row_reaches_normal_create_validation(self):
        class NormalCreateReached(Exception):
            pass
        def reached(*args, **context):
            raise NormalCreateReached()
        obj = SimpleNamespace(env=SimpleNamespace(context={}), with_context=reached)
        values = {'vataga_supplier_id': False, 'vataga_comment': 'TEST new comment'}
        with self.assertRaises(NormalCreateReached):
            line_module.ApprovalProductLine.create(obj, [values])
        self.assertIn('vataga_supplier_id', values)  # Caller data is not mutated.

    def test_inline_supplier_normalization_does_not_allow_audit_or_vendor_injection(self):
        obj = SimpleNamespace(env=SimpleNamespace(context={}))
        for values in ({'vataga_supplier_id': 27}, {'vataga_supplier_id': False, 'vataga_approval_recorded': False},
                       {'vataga_selected_supplier_id': False}, {'vataga_filled_after_approval': True}):
            with self.subTest(values=values), self.assertRaises(AccessError):
                line_module.ApprovalProductLine.create(obj, [values])

    def actor(self, owner=False, approval=False, purchase_manager=False, buyer=False,
              readable=True, company=True, history=False, status='approved', kind='purchase', write_acl=True):
        actor = object()
        def read():
            if not readable:
                raise AccessError('Hidden request')
        parent = SimpleNamespace(approval_type=kind, request_owner_id=actor if owner else object(),
            request_status=status, _vataga_check_access=read,
            _vataga_has_purchase_history=lambda: history)
        groups = {'approvals.group_approval_manager': approval,
                  'purchase.group_purchase_manager': purchase_manager,
                  'purchase.group_purchase_user': buyer or purchase_manager}
        user = SimpleNamespace(has_group=lambda name: groups.get(name, False))
        if owner:
            parent.request_owner_id = user
        return SimpleNamespace(ensure_one=lambda: None, approval_request_id=parent,
            check_access_rights=lambda *args, **kw: write_acl,
            company_id=1, env=SimpleNamespace(user=user, companies=[1] if company else [2]))

    def test_comments_remain_available_to_all_three_actors_in_every_status(self):
        for status in ('new', 'pending', 'approved', 'refused', 'cancel'):
            for group in ('owner', 'approval', 'purchase_manager'):
                self.assertTrue(operations.ApprovalProductLine._vataga_metadata_access(
                    self.actor(**{group: True}, status=status, history=True)))

    def test_comments_do_not_grant_stranger_other_category_or_cross_company_access(self):
        for kwargs in ({}, {'owner': True, 'company': False}, {'approval': True, 'kind': 'other'},
                       {'owner': True, 'write_acl': False}):
            self.assertFalse(operations.ApprovalProductLine._vataga_metadata_access(self.actor(**kwargs)))
        with self.assertRaises(AccessError):
            operations.ApprovalProductLine._vataga_metadata_access(self.actor(approval=True, readable=False))

    def test_vendor_choice_needs_buyer_approved_and_no_any_history(self):
        for buyer, status, history, expected in [
                (True, 'approved', False, True), (False, 'approved', False, False),
                (True, 'new', False, False), (True, 'approved', True, False)]:
            self.assertEqual(operations.ApprovalProductLine._vataga_metadata_access(
                self.actor(buyer=buyer, status=status, history=history), supplier=True), expected)

    def test_audit_escapes_values_and_retains_actual_author(self):
        calls = []
        post = SimpleNamespace(message_post=lambda **kw: calls.append(kw))
        elevated = SimpleNamespace(with_context=lambda **kw: post)
        line = SimpleNamespace(ensure_one=lambda: None, id=17, description='<img onerror=x>',
            approval_request_id=SimpleNamespace(sudo=lambda: elevated),
            env=SimpleNamespace(user=SimpleNamespace(partner_id=SimpleNamespace(id=78))))
        operations.ApprovalProductLine._vataga_log_comment(line, '<script>old</script>', 'new & clear')
        self.assertIn('&lt;script&gt;', str(calls[0]['body']))
        self.assertNotIn('<img', str(calls[0]['body']))
        self.assertEqual(calls[0]['author_id'], 78)
        self.assertEqual(calls[0]['subtype_xmlid'], 'mail.mt_note')

    def test_preflight_is_safe_eval_and_read_only(self):
        code = (ROOT / 'scripts/v14_staging_metadata.py').read_text(encoding='utf8')
        test_expr(code, _SAFE_OPCODES, mode='exec')

    def test_staging_acceptance_helpers_compile_under_real_safe_eval(self):
        for path in ROOT.glob('scripts/v14_staging_*.py'):
            with self.subTest(script=path.name):
                test_expr(path.read_text(encoding='utf8'), _SAFE_OPCODES, mode='exec')

    def test_preflight_distinguishes_installed_database_version_from_new_manifest(self):
        from odoo.addons.base.models.ir_module import Module
        self.assertEqual(Module.installed_version.compute, '_get_latest_version')
        self.assertFalse(Module.latest_version.compute)
        self.assertEqual(Module.latest_version.string, 'Installed Version')
        code = (ROOT / 'scripts/v14_staging_metadata.py').read_text(encoding='utf8')
        self.assertIn("modules.read(['name', 'state', 'latest_version', 'installed_version'])", code)

    def test_copy_clears_only_incompatible_employees_and_keeps_source_unchanged(self):
        domains = []
        flushed = []
        def search(domain):
            self.assertEqual(flushed, [([11, 22], ['active', 'company_id'])])
            domains.append(domain)
            return SimpleNamespace(ids=[22])
        public = SimpleNamespace(search=search)
        model = SimpleNamespace(with_context=lambda **kw: public)
        private = SimpleNamespace(browse=lambda ids: SimpleNamespace(
            flush_recordset=lambda names: flushed.append((ids, names))))
        source = {'x_studio_iniciation': 11, 'x_studio_who_recived': 22, 'quantity': 17}
        obj = SimpleNamespace(env={'hr.employee.public': model, 'hr.employee': private})
        result = requests.ApprovalRequest._vataga_copy_compatible_employees(obj, source, SimpleNamespace(id=3))
        self.assertEqual(result, {'x_studio_iniciation': False, 'x_studio_who_recived': 22})
        self.assertEqual(source, {'x_studio_iniciation': 11, 'x_studio_who_recived': 22, 'quantity': 17})
        self.assertIn(('active', '=', True), domains[0])
        self.assertIn(('company_id', 'in', [False, 3]), domains[0])

    def test_copy_clears_unreadable_employees_without_sudo(self):
        def denied(domain):
            raise AccessError('No public employee access')
        model = SimpleNamespace(with_context=lambda **kw: SimpleNamespace(search=denied))
        private = SimpleNamespace(browse=lambda ids: SimpleNamespace(flush_recordset=lambda names: None))
        obj = SimpleNamespace(env={'hr.employee.public': model, 'hr.employee': private})
        self.assertEqual(requests.ApprovalRequest._vataga_copy_compatible_employees(
            obj, {'x_studio_iniciation': 11}, SimpleNamespace(id=3)), {'x_studio_iniciation': False})

    def test_readonly_table_exposes_only_explicit_metadata_editors(self):
        xml = etree.parse(str(ROOT / 'views/approval_request_views.xml'))
        for name, widget in [('vataga_comment', 'vataga_line_comment'),
                             ('vataga_supplier_id', 'vataga_line_supplier')]:
            self.assertEqual(xml.xpath("//field[@name='%s']" % name)[0].get('widget'), widget)
        readonly = xml.xpath("//xpath[@expr=\"//field[@name='product_line_ids']\"]/attribute[@name='readonly']")[0]
        self.assertEqual(readonly.get('add'), 'vataga_lines_locked')

    def test_supplier_click_guard_also_cancels_native_autocomplete_anchor_navigation(self):
        xml = etree.parse(str(ROOT / 'static/src/line_metadata.xml'))
        guard = xml.xpath("//t[@t-name='approvals_purchase_vataga.LineSupplier']/xpath/attribute[@name='t-on-click.stop.prevent']")
        self.assertEqual(len(guard), 1)
        # Native AutoComplete options are anchors with href='#'. Stopping
        # propagation alone bypasses Odoo's global click prevention and sends
        # the current form to the home action, despite a successful RPC write.
        source = os.environ.get('VATAGA_ODOO_SOURCE')
        if source:
            native = etree.parse(str(Path(source) /
                'addons/web/static/src/core/autocomplete/autocomplete.xml'))
            self.assertTrue(native.xpath("//a[@role='option' and @href='#']"))


if __name__ == '__main__':
    unittest.main()
