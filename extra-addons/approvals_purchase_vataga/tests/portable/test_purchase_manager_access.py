"""Access-policy contracts; real cross-user ORM tests live in the EE suite."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lxml import etree
from support import ROOT
from test_odoo_contracts import request_module, line_module, workflow_internal, UserError, AccessError


class TestPurchaseManagerPolicy(unittest.TestCase):
    def test_additive_rules_never_grant_other_categories_creation_or_deletion(self):
        records = etree.parse(str(ROOT/'security/purchase_manager_rules.xml')).xpath('//record')
        self.assertEqual(len(records), 5)
        for record in records:
            self.assertEqual(record.get('model'), 'ir.rule')
            fields = {f.get('name'): f for f in record.findall('field')}
            self.assertEqual(fields['groups'].get('eval'), "[(4, ref('purchase.group_purchase_manager'))]")
            self.assertIn("'purchase'", fields['domain_force'].text)
            self.assertIn('company_ids', fields['domain_force'].text)
            self.assertEqual(fields['perm_create'].get('eval'), 'False')
            self.assertEqual(fields['perm_unlink'].get('eval'), 'False')
            if fields['perm_write'].get('eval') == 'True':
                self.assertIn("'approved'", fields['domain_force'].text)
            if fields['model_id'].get('ref') == 'approvals.model_approval_approver':
                self.assertEqual(fields['perm_write'].get('eval'), 'False')

    def test_registry_owner_scope_exempts_only_actual_purchase_manager_or_approval_role(self):
        for registry, approval, purchase, expected in [
                (True, False, False, True), (True, False, True, False),
                (True, True, False, False), (False, False, False, False)]:
            model = SimpleNamespace(env=SimpleNamespace(context={'vataga_purchase_registry': registry},
                user=SimpleNamespace(has_group=lambda name: {
                    'approvals.group_approval_user': approval,
                    'purchase.group_purchase_manager': purchase}[name])))
            self.assertEqual(bool(line_module.ApprovalProductLine._vataga_registry_owner_only(model)), expected)

    def test_admin_deletion_exception_has_strict_status_and_history_boundaries(self):
        for admin in (False, True):
            for status in ('new', 'pending', 'approved', 'refused', 'cancel'):
                for history in (False, True):
                    record = SimpleNamespace(
                        ensure_one=lambda: None, approval_type='purchase', vataga_purchase_managed=True,
                        request_status=status, _vataga_has_purchase_history=lambda: history,
                        _vataga_is_locked=lambda: True,
                        env=SimpleNamespace(user=SimpleNamespace(has_group=lambda group: admin)))
                    expected = admin and status in ('new', 'cancel') and not history
                    self.assertEqual(request_module.ApprovalRequest._vataga_delete_allowed(record), expected,
                                     (admin, status, history))

    def test_existing_unlocked_owner_draft_delete_policy_is_preserved(self):
        record = SimpleNamespace(ensure_one=lambda: None, approval_type='purchase', vataga_purchase_managed=True,
            request_status='new', _vataga_has_purchase_history=lambda: False, _vataga_is_locked=lambda: False,
            env=SimpleNamespace(user=SimpleNamespace(has_group=lambda group: False)))
        self.assertTrue(request_module.ApprovalRequest._vataga_delete_allowed(record))

    def test_forged_rpc_context_cannot_delete_locked_lines(self):
        class Parents(list):
            ids = [71]
            def _vataga_check_access(self, mode): pass
            def _vataga_lock(self): pass
        parent = SimpleNamespace(_vataga_is_purchase=lambda: True, _vataga_is_locked=lambda: True, _vataga_has_purchase_history=lambda: False)
        class Lines(list):
            approval_request_id = Parents([parent])
            def filtered(self, predicate): return self
        for token, ids in [(True, [71]), ('REQUEST_DELETE', [71]),
                           (workflow_internal.REQUEST_DELETE, [72])]:
            lines = Lines([SimpleNamespace(approval_request_id=parent)])
            lines.env = SimpleNamespace(user=SimpleNamespace(has_group=lambda name: False), context={
                '_vataga_request_delete': token, '_vataga_delete_parent_ids': ids})
            with patch.object(line_module, '_', lambda text: text), self.assertRaises(UserError):
                line_module.ApprovalProductLine.unlink(lines)

    def test_admin_line_delete_flag_is_independent_of_status_and_completeness(self):
        class Lines(list):
            def check_access_rights(self, mode, raise_exception=False): return self.acl
        for status in ('new', 'pending', 'approved', 'refused', 'cancel'):
            for admin, acl, history, write, expected in (
                    (True, True, False, True, True), (False, True, False, True, False),
                    (True, False, False, True, False), (True, True, True, True, False),
                    (True, True, False, False, False)):
                def check(mode):
                    if not write: raise AccessError('No parent permission')
                parent = SimpleNamespace(request_status=status, _vataga_is_purchase=lambda: True,
                    _vataga_has_purchase_history=lambda: history, _vataga_check_access=check)
                line = SimpleNamespace(id=7, approval_request_id=parent, company_id=1)
                records = Lines([line]); records.acl = acl
                records.env = SimpleNamespace(user=SimpleNamespace(has_group=lambda name: admin), companies=[1])
                line_module.ApprovalProductLine._compute_vataga_can_delete_line(records)
                self.assertEqual(line.vataga_can_delete_line, expected, (status, admin, history, write))

    def test_admin_action_does_not_make_readonly_table_editable(self):
        from odoo.tools.safe_eval import safe_eval
        document = etree.parse(str(ROOT/'views/approval_request_views.xml'))
        button = document.xpath('//button[@name="action_vataga_delete_line" and @icon]')[0]
        self.assertEqual(button.get('groups'), 'approvals.group_approval_manager')
        self.assertEqual(button.get('type'), 'object')
        for kind, locked, hidden in [('purchase', True, False), ('purchase', False, True), (False, True, True)]:
            self.assertEqual(safe_eval(button.get('column_invisible'), {
                'parent': SimpleNamespace(approval_type=kind, vataga_lines_locked=locked)}), hidden)
        readonly = document.xpath('//xpath[@expr="//field[@name=\'product_line_ids\']"]/attribute[@name="readonly"]')[0]
        self.assertEqual(readonly.get('add'), 'vataga_lines_locked')
