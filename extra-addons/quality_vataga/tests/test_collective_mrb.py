from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install', 'quality_collective_mrb')
class TestCollectiveMRB(TransactionCase):
    def test_legacy_quality_unbuild_is_closed_but_unrelated_native_unbuild_works(self):
        product = self.env['product.product'].create({'name': 'Isolated native unbuild FG', 'type': 'product'})
        component = self.env['product.product'].create({'name': 'Isolated native unbuild raw', 'type': 'product'})
        bom = self.env['mrp.bom'].create({'product_tmpl_id': product.product_tmpl_id.id,
            'product_qty': 1, 'bom_line_ids': [Command.create({'product_id': component.id, 'product_qty': 1})]})
        stock = self.env.ref('stock.stock_location_stock')
        quant = self.env['stock.quant']
        quant._update_available_quantity(product, stock, 1)
        alert = self._alert(decision_type='unbuild')
        count = self.env['mrp.unbuild'].search_count([])
        with self.assertRaisesRegex(UserError, 'керовану заявку D'), self.env.cr.savepoint():
            alert._unbuild_board_batch(False, False, False, 1, {}, {})
        self.assertEqual(self.env['mrp.unbuild'].search_count([]), count)
        self.assertEqual(quant._get_available_quantity(product, stock), 1)
        document = self.env['mrp.unbuild'].create({'product_id': product.id, 'product_qty': 1,
            'product_uom_id': product.uom_id.id, 'bom_id': bom.id,
            'location_id': stock.id, 'location_dest_id': stock.id})
        document.action_validate()
        self.assertEqual(document.state, 'done')
        self.assertEqual(quant._get_available_quantity(product, stock), 0)
        self.assertEqual(quant._get_available_quantity(component, stock), 1)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = 'base.group_user,quality_vataga.group_quality_board_approval'
        user_env = cls.env(context=dict(cls.env.context, no_reset_password=True))
        cls.first = new_test_user(user_env, login='quality_mrb_first', groups=groups)
        cls.second = new_test_user(user_env, login='quality_mrb_second', groups=groups)
        cls.outsider = new_test_user(user_env, login='quality_mrb_other', groups=groups)
        cls.coordinator = new_test_user(user_env, login='quality_mrb_coordinator',
                                        groups='base.group_user,quality.group_quality_manager')
        cls.category = cls.env['approval.category'].create({
            'name': 'Quality MRB unanimous tests', 'company_id': cls.env.company.id,
            'approval_minimum': 2, 'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True})
                             for user in (cls.first, cls.second)]})
        cls.team = cls.env['quality.alert.team'].create({
            'name': 'Quality MRB tests', 'quality_mrb_category_id': cls.category.id})

    def _alert(self, **values):
        return self.env['quality.alert'].create(dict({
            'name': 'Collective MRB isolated test', 'company_id': self.env.company.id,
            'team_id': self.team.id, 'decision_type': 'scrap', 'decision_reason': 'Test reason',
            'approval_user_id': self.first.id}, **values))

    def _request(self, alert=None):
        alert = alert or self._alert()
        alert.action_send_for_board_approval()
        return alert.quality_mrb_request_id

    def _return(self, request, actor, reason='Test rejection', mode='refuse'):
        return self.env['quality.mrb.return'].with_user(actor).create({
            'request_id': request.id, 'mode': mode, 'reason': reason})

    def test_mrb_all_required_own_votes_no_legacy_rpc_shortcut(self):
        request = self._request()
        alert = request.quality_mrb_alert_id
        self.assertTrue(alert.quality_mrb_required)
        self.assertEqual(sorted(request.approver_ids.user_id.ids), sorted((self.first | self.second).ids))
        self.assertTrue(all(request.approver_ids.mapped('required')))
        alert.with_user(self.first).action_approve_technical_board()
        self.assertFalse(alert.is_approved)
        with self.assertRaises(UserError):
            alert.with_user(self.first).action_execute_board_quarantine()
        request.with_user(self.first).action_approve()
        self.assertFalse(alert.is_approved)
        request.with_user(self.second).action_approve()
        self.assertTrue(alert.is_approved)
        self.assertEqual(alert.approved_by_id, self.first)
        self.assertEqual(alert.stage_id, self.env.ref('quality_vataga.quality_alert_stage_board_execution'))
        self.assertEqual(request.with_user(self.second).env.uid, self.second.id)
        self.assertTrue(request.with_user(self.first).action_approve())
        self.assertEqual(len(alert.quality_mrb_request_ids), 1)

    def test_mrb_refusal_requires_reason_preserves_old_votes_new_revision(self):
        request = self._request()
        alert = request.quality_mrb_alert_id
        request.with_user(self.first).action_approve()
        action = request.with_user(self.second).action_refuse()
        self.assertEqual(action['res_model'], 'quality.mrb.return')
        self.assertFalse(request.quality_mrb_invalidated_at)
        with self.assertRaises(UserError):
            self._return(request, self.second, reason='   ').action_confirm()
        self._return(request, self.second).action_confirm()
        self.assertTrue(request.quality_mrb_invalidated_at)
        self.assertEqual(request.approver_ids.filtered(lambda row: row.user_id == self.first).status, 'approved')
        self.assertEqual(request.approver_ids.filtered(lambda row: row.user_id == self.second).status, 'refused')
        self.assertFalse(alert.is_approved)
        self.assertTrue(alert.is_board_analysis_stage)
        with self.assertRaises(UserError):
            request.with_user(self.first).action_approve()
        alert.write({'decision_reason': 'Revised explicit proposal'})
        alert.action_send_for_board_approval()
        revised = alert.quality_mrb_request_id
        self.assertNotEqual(revised, request)
        self.assertEqual(revised.quality_mrb_revision, 2)
        self.assertTrue(all(row.status == 'pending' for row in revised.approver_ids))
        self.assertEqual(request.quality_mrb_snapshot['decision_reason'], 'Test reason')
        self.assertEqual(len(alert.quality_mrb_request_ids), 2)

    def test_mrb_direct_status_links_defaults_and_foreign_voter_rejected(self):
        request = self._request()
        alert = request.quality_mrb_alert_id
        row = request.approver_ids[:1]
        for operation in (
            lambda: request.write({'request_status': 'approved'}),
            lambda: request.with_context(quality_vataga_mrb=True).write({'request_status': 'approved'}),
            lambda: request.write({'quality_mrb_alert_id': False}),
            lambda: request.write({'quality_mrb_snapshot': {}}),
            lambda: row.write({'status': 'approved'}),
            lambda: row.with_context(quality_vataga_mrb=True).write({'required': False}),
            lambda: row.write({'request_id': self._request().id}),
            lambda: row.unlink(),
            lambda: self.env['approval.approver'].create({'request_id': request.id, 'user_id': self.outsider.id}),
            lambda: alert.write({'quality_mrb_required': False}),
            lambda: alert.write({'quality_mrb_request_id': False}),
            lambda: request.with_user(self.outsider).action_approve(),
            lambda: request.with_user(self.first).action_approve(row),
        ):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                operation()
        self.assertFalse(alert.is_approved)
        self.assertTrue(all(item.status == 'pending' for item in request.approver_ids))
        defaulted = self.env['approval.request'].with_context(
            default_quality_mrb_alert_id=alert.id, default_quality_mrb_snapshot={'forged': True},
            default_quality_mrb_revision=99).create({'name': 'Ordinary request', 'category_id': self.category.id})
        self.assertFalse(defaulted.quality_mrb_alert_id)
        self.assertFalse(defaulted.quality_mrb_snapshot)
        self.assertEqual(defaulted.quality_mrb_revision, 0)

    def test_mrb_decision_and_history_frozen_until_explicit_rework(self):
        request = self._request()
        alert = request.quality_mrb_alert_id
        request.with_user(self.first).action_approve()
        for operation in (
            lambda: alert.write({'decision_reason': 'Changed after one vote'}),
            lambda: alert.write({'team_id': self.env['quality.alert.team'].create({'name': 'Unconfigured'}).id}),
            lambda: request.write({'category_id': False}),
            lambda: request.action_cancel(), lambda: request.action_draft(),
            lambda: request.action_withdraw(), lambda: request.unlink(),
            lambda: self.category.unlink(), lambda: self.team.unlink(), lambda: self.first.unlink(),
        ):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                operation()
        with self.assertRaises(AccessError):
            self._return(request, self.first, mode='revise').action_confirm()
        self._return(request, self.coordinator, reason='Coordinator revision', mode='revise').action_confirm()
        alert.write({'decision_type': 'unbuild', 'decision_reason': 'Revised D proposal'})
        self.assertTrue(request.quality_mrb_invalidated_at)
        self.assertEqual(request.quality_mrb_snapshot['decision_type'], 'scrap')

    def test_mrb_category_membership_change_revokes_even_if_restored(self):
        request = self._request()
        alert = request.quality_mrb_alert_id
        request.with_user(self.first).action_approve()
        member = self.category.approver_ids[:1]
        member.write({'required': False})
        self.assertTrue(request.quality_mrb_invalidated_at)
        self.assertTrue(alert.is_board_analysis_stage)
        member.write({'required': True})
        with self.assertRaises(UserError):
            request.with_user(self.second).action_approve()
        alert.action_send_for_board_approval()
        self.assertEqual(alert.quality_mrb_request_id.quality_mrb_revision, 2)
        self.assertTrue(all(row.status == 'pending' for row in alert.quality_mrb_request_id.approver_ids))

    def test_mrb_policy_rejects_quorum_manager_optional_and_wrong_executor(self):
        for values in ({'approval_minimum': 1}, {'manager_approval': 'required'}, {'approver_sequence': True}):
            with self.env.cr.savepoint():
                self.category.write(values)
                alert = self._alert()
                with self.assertRaises(UserError):
                    alert.action_send_for_board_approval()
                self.assertTrue(alert.is_board_analysis_stage)
                self.category.write({'approval_minimum': 2, 'manager_approval': False, 'approver_sequence': False})
        alert = self._alert(approval_user_id=self.outsider.id)
        with self.assertRaises(UserError):
            alert.action_send_for_board_approval()
        self.assertFalse(alert.quality_mrb_request_id)

    def test_mrb_full_control_child_mutations_cannot_change_signed_version(self):
        alert = self._alert(decision_type='full_control')
        line = self.env['quality.alert.full.control.line'].create({
            'alert_id': alert.id, 'checked_qty': 2, 'good_qty': 1, 'bad_qty': 1})
        request = self._request(alert)
        for operation in (lambda: line.write({'good_qty': 2, 'bad_qty': 0}), lambda: line.unlink(),
                          lambda: self.env['quality.alert.full.control.line'].create({
                              'alert_id': alert.id, 'checked_qty': 1, 'good_qty': 1, 'bad_qty': 0})):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                operation()
        self.assertEqual(request.quality_mrb_snapshot['full_control'][0]['bad'], 1)

    def test_mrb_unconfigured_team_native_approvals_and_board_stay_unchanged(self):
        ordinary_team = self.env['quality.alert.team'].create({'name': 'Legacy board team'})
        alert = self._alert(team_id=ordinary_team.id)
        alert.action_send_for_board_approval()
        alert.with_user(self.first).action_approve_technical_board()
        self.assertTrue(alert.is_approved)
        self.assertFalse(alert.quality_mrb_request_id)
        request = self.env['approval.request'].create({
            'name': 'Ordinary native non-MRB approval', 'category_id': self.category.id,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True})
                             for user in (self.first, self.second)]})
        request.action_confirm()
        request.with_user(self.first).action_approve()
        request.with_user(self.second).action_approve()
        self.assertEqual(request.request_status, 'approved')
        self.assertFalse(request.quality_mrb_alert_id)
