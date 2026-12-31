from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from ..models.bill_approval import ACCOUNTANT, ACCOUNTING_NOTE, FINAL, FINAL_NOTE, MODERATOR
from .common import InvoiceHeaderAnalyticsCommon


@tagged('post_install', '-at_install')
class TestBillApproval(InvoiceHeaderAnalyticsCommon):
    def _bill(self, rating='approved', moderated=True):
        if not {MODERATOR, ACCOUNTANT, FINAL}.issubset(self.env['account.move']._fields):
            self.skipTest('Requires the staging Studio approval fields')
        self.partner_a.supplier_reliability_rating_id = rating and self.env.ref(
            'supplier_reliability_rating.supplier_reliability_rating_' + rating
        )
        return self._create_header_invoice(
            headers={}, move_type='in_invoice', **{MODERATOR: moderated},
        )

    def test_threshold_and_history(self):
        for total, rating, expected in (
            (49999.99, 'approved', True), (50000, 'approved', False),
            (50000.01, 'approved', False), (10000, 'trial', False),
            (10000, 'blocked', False), (10000, False, False),
        ):
            with self.subTest(total=total, rating=rating):
                bill = self._bill(rating)
                with patch.object(type(bill), '_vataga_bill_total_uah', return_value=total):
                    bill._vataga_accountant_approve()
                    bill._vataga_accountant_approve()
                self.assertTrue(bill[ACCOUNTANT])
                self.assertEqual(bill[FINAL], expected)
                bodies = bill.message_ids.mapped('body')
                self.assertEqual(sum(ACCOUNTING_NOTE in body for body in bodies), 1)
                self.assertEqual(sum(FINAL_NOTE in body for body in bodies), int(expected))

    def test_missing_moderator(self):
        bill = self._bill(moderated=False)
        with self.assertRaises(UserError):
            bill._vataga_accountant_approve()
        self.assertFalse(bill[ACCOUNTANT])
        self.assertFalse(bill[FINAL])

    def test_manual_final_denied(self):
        bill = self._bill()
        user = self.env['res.users'].create({
            'name': 'Bill approval test', 'login': 'vataga_bill_approval_test',
            'groups_id': [Command.set(self.env.ref('account.group_account_user').ids)],
            'company_id': bill.company_id.id,
            'company_ids': [Command.set(bill.company_id.ids)],
        })
        with self.assertRaises(AccessError):
            bill.with_user(user).write({FINAL: True})

    def test_company_currency_total(self):
        bill = self._bill()
        if bill.company_currency_id == self.env.ref('base.UAH'):
            self.assertEqual(bill._vataga_bill_total_uah(), abs(bill.amount_total_signed))
        else:
            with patch.object(type(bill.currency_id), '_convert', return_value=50000) as convert:
                self.assertEqual(bill._vataga_bill_total_uah(), 50000)
                convert.assert_called_once_with(
                    abs(bill.amount_total), self.env.ref('base.UAH'), bill.company_id, bill.date,
                )
