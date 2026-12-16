from lxml import etree

from odoo import Command, fields
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools.safe_eval import safe_eval


@tagged('post_install', '-at_install')
class TestVendorStorno(AccountTestInvoicingCommon):
    @classmethod
    def setup_company_data(cls, company_name, **kwargs):
        # Standard test fixtures use underscores, forbidden by this project's partner validation.
        return super().setup_company_data(company_name.replace('_', '-'), **kwargs)

    def _purchase_line(self):
        return self.env['purchase.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [Command.create({
                'name': 'Storno test product', 'product_id': self.product_a.id,
                'product_qty': 1, 'product_uom': self.product_a.uom_po_id.id,
                'price_unit': 100, 'date_planned': fields.Datetime.now(),
            })],
        }).order_line

    def _vendor_move(self, move_type='in_invoice', purchase_line=None, **extra):
        purchase_lines = purchase_line or [None]
        return self.env['account.move'].create({
            'move_type': move_type,
            'partner_id': self.partner_a.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({
                'product_id': self.product_a.id, 'price_unit': 100,
                'tax_ids': [Command.clear()],
                'purchase_line_id': line.id if line else False,
            }) for line in purchase_lines],
            **extra,
        })

    def _payable_lines(self, move):
        return move.line_ids.filtered(lambda line: line.account_id.account_type == 'liability_payable')

    def test_reversal_keeps_line_distribution_instead_of_header(self):
        plan = self.env.ref('analytic_vataga.account_analytic_plan_seller_contract')
        contracts = self.env['account.analytic.account'].create([
            {'name': 'Storno allocation A', 'plan_id': plan.id},
            {'name': 'Storno allocation B', 'plan_id': plan.id},
        ])
        bill = self._vendor_move(seller_contract_id=contracts[0].id)
        distribution = {str(contracts[0].id): 50, str(contracts[1].id): 50}
        bill.invoice_line_ids.analytic_distribution = distribution
        bill.action_post()
        wizard = self.env['account.move.reversal'].with_context(
            active_model='account.move', active_ids=bill.ids,
        ).create({'journal_id': bill.journal_id.id})
        wizard.refund_moves()
        refund = wizard.new_move_ids
        self.assertEqual(refund.reversed_entry_id, bill)
        self.assertEqual(refund.invoice_line_ids.analytic_distribution, distribution)
        refund.action_post()
        self.assertEqual(refund.invoice_line_ids.analytic_distribution, distribution)

    def _register_payment(self, move):
        return self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=move.ids,
        ).create({
            'journal_id': self.company_data['default_journal_bank'].id,
            # Enter purposes explicitly so the fixture also works without the ERP UA contract addons.
            'purpose_dcu': 'Storno integration test', 'purpose_pumb': 'Storno integration test',
        })._create_payments()

    def _bank_match(self, lines, amount, journal=None):
        statement = self.env['account.bank.statement.line'].create({
            'payment_ref': 'Storno integration test',
            'partner_id': self.partner_a.id,
            'amount': amount,
            'journal_id': (journal or self.company_data['default_journal_bank']).id,
        })
        # Use the same ORM reconciliation as the bank widget, without requiring Enterprise UI.
        _, suspense, _ = statement._seek_for_lines()
        suspense.with_context(skip_account_move_synchronization=True).account_id = lines.account_id
        (lines | suspense).reconcile()
        return suspense

    def _assert_states(self, move, payment, display=None):
        self.assertEqual(move.payment_state, payment)
        self.assertEqual(move.vataga_storno_payment_display, display or payment)

    def test_paid_vendor_bills_with_same_purchase_and_one_refund(self):
        order_line = self._purchase_line()
        bill_a = self._vendor_move(purchase_line=order_line)
        bill_b = self._vendor_move(purchase_line=order_line)
        refund = self._vendor_move('in_refund', purchase_line=order_line)
        self.assertFalse(refund.vataga_storno_bill_id)
        (bill_a | bill_b | refund).action_post()
        self._assert_states(bill_a, 'not_paid')
        refund.vataga_storno_bill_id = bill_a
        self._assert_states(bill_a, 'not_paid')

        payment = self._register_payment(bill_a)
        liquidity = payment._seek_for_lines()[0]
        matched_payment_line = self._bank_match(liquidity, -100)
        self._bank_match(self._payable_lines(bill_b), -100)
        self._assert_states(bill_a, 'paid')  # Refund still unpaid.
        refund.vataga_storno_bill_id = False
        self._bank_match(self._payable_lines(refund), 100)
        self._assert_states(bill_a, 'paid')  # Both paid but no link.

        refund.vataga_storno_bill_id = bill_a
        self._assert_states(bill_a, 'paid', 'storno')
        self._assert_states(bill_b, 'paid')
        self._assert_states(refund, 'paid')

        matched_payment_line.remove_move_reconcile()
        # Community can still report 'paid' after removing just the payment-to-bank link.
        self.assertIn(bill_a.payment_state, ('paid', 'in_payment'))
        self.assertEqual(bill_a.vataga_storno_payment_display, bill_a.payment_state)
        (liquidity | matched_payment_line).reconcile()
        self._assert_states(bill_a, 'paid', 'storno')

        refund.vataga_storno_bill_id = bill_b
        self._assert_states(bill_a, 'paid')
        self._assert_states(bill_b, 'paid', 'storno')
        refund.vataga_storno_bill_id = False
        self._assert_states(bill_b, 'paid')

        refund.vataga_storno_bill_id = bill_b
        refund.button_draft()
        self._assert_states(bill_b, 'paid')
        refund.button_cancel()
        self._assert_states(bill_b, 'paid')
        self.assertEqual(refund.vataga_storno_bill_id, bill_b)

    def test_paid_without_bank_statement(self):
        # Using the bank account itself as outstanding sets is_matched without a statement.
        journal = self.company_data['default_journal_bank']
        methods = journal.outbound_payment_method_line_ids | journal.inbound_payment_method_line_ids
        methods.payment_account_id = journal.default_account_id
        bill = self._vendor_move()
        refund = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        (bill | refund).action_post()
        self.assertTrue(self._register_payment(bill).is_matched)
        self.assertTrue(self._register_payment(refund).is_matched)
        self._assert_states(bill, 'paid')
        self._assert_states(refund, 'paid')

    def test_paid_refund_without_paid_bill_and_cash_is_not_bank(self):
        bill = self._vendor_move()
        refund = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        (bill | refund).action_post()
        self._bank_match(self._payable_lines(refund), 100)
        self._assert_states(refund, 'paid')
        self._assert_states(bill, 'not_paid')
        cash = self.env['account.journal'].create({'name': 'Cash storno', 'type': 'cash', 'code': 'CSSTR'})
        self._bank_match(self._payable_lines(bill), -100, journal=cash)
        self._assert_states(bill, 'paid')

    def test_wizard_sets_each_link_and_preserves_standard_reversed_status(self):
        line = self._purchase_line()
        bills = self._vendor_move(purchase_line=line) | self._vendor_move()
        bills.action_post()
        wizard = self.env['account.move.reversal'].with_context(
            active_model='account.move', active_ids=bills.ids,
        ).create({'journal_id': bills.journal_id.id})
        wizard.refund_moves()
        self.assertEqual(wizard.new_move_ids.vataga_storno_bill_id, bills)
        for refund in wizard.new_move_ids:
            self.assertEqual(refund.move_type, 'in_refund')
            self.assertEqual(refund.vataga_storno_bill_id, refund.reversed_entry_id)
            refund.action_post()
            bill = refund.reversed_entry_id
            # Some versions reconcile on posting via reversed_entry_id.
            open_terms = (self._payable_lines(bill) | self._payable_lines(refund)).filtered(
                lambda line: not line.reconciled
            )
            if open_terms:
                open_terms.reconcile()
            self._assert_states(bill, 'reversed')

    def test_link_server_validation_and_multiple_purchase_orders(self):
        orders = self._purchase_line() | self._purchase_line()
        bill = self._vendor_move(purchase_line=orders[1])
        wrong_order = self._vendor_move(purchase_line=self._purchase_line())
        wrong_vendor = self._vendor_move(purchase_line=orders[1], partner_id=self.partner_b.id)
        cancelled = self._vendor_move(purchase_line=orders[1])
        cancelled.button_cancel()
        refund = self._vendor_move('in_refund', purchase_line=orders)
        self.assertEqual(refund.vataga_storno_purchase_ids, orders.order_id)
        refund.vataga_storno_bill_id = bill
        for target in (wrong_order, wrong_vendor, cancelled, refund):
            with self.assertRaises(ValidationError), self.cr.savepoint():
                refund.vataga_storno_bill_id = target
        with self.assertRaises(ValidationError), self.cr.savepoint():
            bill.vataga_storno_bill_id = bill
        with self.assertRaises(ValidationError), self.cr.savepoint():
            refund.partner_id = self.partner_b

        company = self.company_data_2
        foreign_bill = self.env['account.move'].with_company(company['company']).create({
            'move_type': 'in_invoice', 'partner_id': self.partner_a.id,
            'journal_id': company['default_journal_purchase'].id,
        })
        with self.assertRaises(ValidationError), self.cr.savepoint():
            refund.vataga_storno_bill_id = foreign_bill

        contact = self.env['res.partner'].create({'name': 'Vendor contact', 'parent_id': self.partner_a.id})
        no_purchase = self._vendor_move('in_refund', partner_id=contact.id, vataga_storno_bill_id=bill.id)
        self.assertFalse(no_purchase.vataga_storno_purchase_ids)
        self.assertEqual(no_purchase.vataga_storno_bill_id, bill)

    def test_partial_refund_does_not_reverse_full_bill(self):
        bill = self._vendor_move()
        first = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        second = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        first.invoice_line_ids.price_unit = 40
        (bill | first | second).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        self._bank_match(self._payable_lines(first), 40)
        self._assert_states(second, 'not_paid')
        self._assert_states(bill, 'paid')
        self.assertEqual(first.vataga_storno_bill_id, bill)
        self.assertEqual(first.payment_state, 'paid')

    def test_multiple_paid_refunds_cover_bill_and_unreconcile(self):
        bill = self._vendor_move()
        first = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        second = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        first.invoice_line_ids.price_unit = 40
        second.invoice_line_ids.price_unit = 60
        (bill | first | second).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        self._bank_match(self._payable_lines(first), 40)
        self._assert_states(bill, 'paid')
        bank = self._bank_match(self._payable_lines(second), 60)
        self._assert_states(bill, 'paid', 'storno')
        self.env.invalidate_all()
        self._assert_states(bill, 'paid', 'storno')
        bank.remove_move_reconcile()
        self._assert_states(bill, 'paid')
        (bank | self._payable_lines(second)).reconcile()
        self._assert_states(bill, 'paid', 'storno')
        second.button_draft()
        second.button_cancel()
        self._assert_states(bill, 'paid')
        self.assertEqual(second.vataga_storno_bill_id, bill)

    def test_paid_refund_with_only_partial_bank_confirmation(self):
        bill = self._vendor_move()
        refund = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        (bill | refund).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        payment = self._register_payment(refund)
        liquidity = payment._seek_for_lines()[0]
        self._bank_match(liquidity, 40)
        # With the outstanding account Community can already report paid.
        self.assertIn(refund.payment_state, ('paid', 'in_payment'))
        self.assertEqual(bill.vataga_storno_payment_display, 'paid')
        bank = self._bank_match(liquidity, 60)
        self._assert_states(refund, 'paid')
        self._assert_states(bill, 'paid', 'storno')
        bank.remove_move_reconcile()
        self._assert_states(bill, 'paid')

    def _settle_without_bank(self, document, amount):
        term = self._payable_lines(document)
        inbound = document.move_type == 'in_refund'
        balance = -amount if inbound else amount
        entry = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': self.company_data['default_journal_misc'].id,
            'line_ids': [
                Command.create({
                    'name': 'Non-bank settlement', 'partner_id': document.partner_id.id,
                    'account_id': term.account_id.id, 'balance': balance,
                }),
                Command.create({
                    'name': 'Settlement counterpart',
                    'account_id': self.company_data['default_account_expense'].id,
                    'balance': -balance,
                }),
            ],
        })
        entry.action_post()
        (term | entry.line_ids.filtered(lambda line: line.account_id == term.account_id)).reconcile()

    def test_only_actual_bank_portion_of_paid_credit_note_counts(self):
        bill = self._vendor_move()
        refund = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        (bill | refund).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        bank = self._bank_match(self._payable_lines(refund), 40)
        self._settle_without_bank(refund, 60)
        self._assert_states(refund, 'paid')
        self._assert_states(bill, 'paid')
        self.assertAlmostEqual(refund._vataga_bank_confirmed_amounts()[refund.id], 40)
        second = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        second.invoice_line_ids.price_unit = 60
        second.action_post()
        self._bank_match(self._payable_lines(second), 60)
        self._assert_states(bill, 'paid', 'storno')
        bank.remove_move_reconcile()
        self.env.invalidate_all()
        self._assert_states(bill, 'paid')

    def test_shared_payment_has_only_proportional_bank_coverage(self):
        bill_a = self._vendor_move()
        bill_b = self._vendor_move()
        first = self._vendor_move('in_refund', vataga_storno_bill_id=bill_a.id)
        second = self._vendor_move('in_refund', vataga_storno_bill_id=bill_b.id)
        (bill_a | bill_b | first | second).action_post()
        self._bank_match(self._payable_lines(bill_a), -100)
        self._bank_match(self._payable_lines(bill_b), -100)
        payment = self.env['account.payment'].create({
            'journal_id': self.company_data['default_journal_bank'].id,
            'partner_id': self.partner_a.id, 'partner_type': 'supplier',
            'payment_type': 'inbound', 'amount': 200,
        })
        payment.action_post()
        liquidity, counterpart, _ = payment._seek_for_lines()
        (counterpart | self._payable_lines(first) | self._payable_lines(second)).reconcile()
        self._bank_match(liquidity, 100)
        coverage = (first | second)._vataga_bank_confirmed_amounts()
        self.assertEqual(coverage, {first.id: 50, second.id: 50})
        self._assert_states(bill_a, 'paid')
        self._assert_states(bill_b, 'paid')
        bank = self._bank_match(liquidity, 100)
        self._assert_states(bill_a, 'paid', 'storno')
        self._assert_states(bill_b, 'paid', 'storno')
        bank.remove_move_reconcile()
        self._assert_states(bill_a, 'paid')
        self._assert_states(bill_b, 'paid')

    def test_full_refund_requires_full_bank_payment_of_bill(self):
        bill = self._vendor_move()
        refund = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        (bill | refund).action_post()
        self._bank_match(self._payable_lines(bill), -40)
        self._settle_without_bank(bill, 60)
        self._bank_match(self._payable_lines(refund), 100)
        self._assert_states(bill, 'paid')

    def test_unlinked_and_unpaid_refunds_do_not_cover_bill(self):
        bill = self._vendor_move()
        partial = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        unlinked = self._vendor_move('in_refund')
        unpaid = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        partial.invoice_line_ids.price_unit = 40
        (bill | partial | unlinked | unpaid).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        self._bank_match(self._payable_lines(partial), 40)
        self._bank_match(self._payable_lines(unlinked), 100)
        self._bank_match(self._payable_lines(unpaid), 60)
        self._assert_states(unpaid, 'partial')
        self._assert_states(bill, 'paid')

    def test_bank_fee_does_not_count_as_money_returned(self):
        bill = self._vendor_move()
        refund = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        (bill | refund).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        statement = self.env['account.bank.statement.line'].create({
            'journal_id': self.company_data['default_journal_bank'].id,
            'partner_id': self.partner_a.id, 'amount': 90, 'payment_ref': 'Refund with fee',
        })
        _, suspense, _ = statement._seek_for_lines()
        statement.move_id.with_context(skip_account_move_synchronization=True).write({'line_ids': [
            Command.update(suspense.id, {
                'account_id': self._payable_lines(refund).account_id.id,
                'balance': -100, 'amount_currency': -100,
            }),
            Command.create({
                'name': 'Bank fee', 'balance': 10,
                'account_id': self.company_data['default_account_expense'].id,
            }),
        ]})
        (suspense | self._payable_lines(refund)).reconcile()
        self._assert_states(refund, 'paid')
        self.assertAlmostEqual(refund._vataga_bank_confirmed_amounts()[refund.id], 90)
        self._assert_states(bill, 'paid')

    def test_currency_rounding_and_several_small_refunds(self):
        bill = self._vendor_move()
        bill.invoice_line_ids.price_unit = 0.30
        first = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        second = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        first.invoice_line_ids.price_unit = 0.10
        second.invoice_line_ids.price_unit = 0.20
        (bill | first | second).action_post()
        self._bank_match(self._payable_lines(bill), -0.30)
        self._bank_match(self._payable_lines(first), 0.10)
        self._assert_states(bill, 'paid')
        self._bank_match(self._payable_lines(second), 0.20)
        self._assert_states(bill, 'paid', 'storno')

    def test_cross_currency_refunds_use_document_date_rate(self):
        foreign = self.currency_data['currency']
        # Stable explicit rates in the isolated test company.
        self.env['res.currency.rate'].create({
            'currency_id': foreign.id, 'company_id': self.env.company.id,
            'name': fields.Date.today(), 'rate': 2,
        })
        bill = self._vendor_move()
        refund = self._vendor_move('in_refund', currency_id=foreign.id, vataga_storno_bill_id=bill.id)
        refund.invoice_line_ids.price_unit = 80  # 40 in company/bill currency.
        (bill | refund).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        self._bank_match(self._payable_lines(refund), 40)
        self._assert_states(refund, 'paid')
        self.assertAlmostEqual(refund._vataga_bank_confirmed_amounts()[refund.id], 80)
        self._assert_states(bill, 'paid')
        second = self._vendor_move('in_refund', currency_id=foreign.id, vataga_storno_bill_id=bill.id)
        second.invoice_line_ids.price_unit = 120
        second.action_post()
        self._bank_match(self._payable_lines(second), 60)
        self._assert_states(bill, 'paid', 'storno')

    def test_foreign_currency_payment_uses_matched_foreign_amount(self):
        foreign = self.currency_data['currency']
        bill = self._vendor_move(currency_id=foreign.id)
        refund = self._vendor_move('in_refund', currency_id=foreign.id, vataga_storno_bill_id=bill.id)
        (bill | refund).action_post()
        # The invoice and credit note each have 100 foreign units = 50 company units.
        self._bank_match(self._payable_lines(bill), -50)
        payment = self._register_payment(refund)
        liquidity = payment._seek_for_lines()[0]
        self._bank_match(liquidity, 20)
        amounts = refund._vataga_bank_confirmed_amounts()
        self.assertAlmostEqual(amounts[refund.id], 40)
        self._assert_states(bill, 'paid')
        last_bank = self._bank_match(liquidity, 30)
        self._assert_states(bill, 'paid', 'storno')
        last_bank.remove_move_reconcile()
        self.env.invalidate_all()
        self._assert_states(bill, 'paid')

    def test_cash_and_bank_split_does_not_prove_full_refund(self):
        bill = self._vendor_move()
        refund = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        (bill | refund).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        self._bank_match(self._payable_lines(refund), 40)
        cash = self.env['account.journal'].create({'name': 'Cash split', 'type': 'cash', 'code': 'SPLCS'})
        self._bank_match(self._payable_lines(refund), 60, journal=cash)
        self._assert_states(refund, 'paid')
        self._assert_states(bill, 'paid')

    def test_shared_bank_transaction_cannot_cover_more_than_its_cash(self):
        bill = self._vendor_move()
        first = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        second = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        first.invoice_line_ids.price_unit = 40
        second.invoice_line_ids.price_unit = 60
        (bill | first | second).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        self._bank_match(self._payable_lines(first) | self._payable_lines(second), 100)
        self._assert_states(bill, 'paid', 'storno')
        amounts = (first | second)._vataga_bank_confirmed_amounts()
        self.assertEqual(amounts, {first.id: 40, second.id: 60})

    def test_one_cent_short_of_full_return_is_not_storno(self):
        bill = self._vendor_move()
        refund = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        refund.invoice_line_ids.price_unit = 99.99
        (bill | refund).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        self._bank_match(self._payable_lines(refund), 99.99)
        self._assert_states(bill, 'paid')

    def test_same_foreign_currency_across_different_exchange_rates(self):
        foreign = self.currency_data['currency']
        bill = self._vendor_move(currency_id=foreign.id)
        bill.action_post()
        self._bank_match(self._payable_lines(bill), -50)
        self.env['res.currency.rate'].create({
            'currency_id': foreign.id, 'company_id': self.env.company.id,
            'name': fields.Date.today(), 'rate': 4,
        })
        refund = self._vendor_move('in_refund', currency_id=foreign.id, vataga_storno_bill_id=bill.id)
        refund.action_post()
        self._bank_match(self._payable_lines(refund), 25)
        # The nominal amount returned is 100 foreign units in both documents.
        self._assert_states(bill, 'paid', 'storno')

    def test_currency_conversion_keeps_rounding_until_refunds_are_summed(self):
        foreign = self.currency_data['currency']
        self.env['res.currency.rate'].create({
            'currency_id': foreign.id, 'company_id': self.env.company.id,
            'name': fields.Date.today(), 'rate': 3,
        })
        bill = self._vendor_move()
        bill.invoice_line_ids.price_unit = 1
        refunds = self.env['account.move']
        for _ in range(3):
            refund = self._vendor_move('in_refund', currency_id=foreign.id, vataga_storno_bill_id=bill.id)
            refund.invoice_line_ids.price_unit = 1
            refunds |= refund
        (bill | refunds).action_post()
        self._bank_match(self._payable_lines(bill), -1)
        for refund in refunds:
            # Settle the foreign units in a foreign-currency bank journal.
            bank = self.env['account.bank.statement.line'].create({
                'journal_id': self.company_data['default_journal_bank'].id,
                'partner_id': self.partner_a.id, 'amount': 0.33,
                'foreign_currency_id': foreign.id, 'amount_currency': 1,
                'payment_ref': 'Foreign rounding',
            })
            _, suspense, _ = bank._seek_for_lines()
            suspense.with_context(skip_account_move_synchronization=True).account_id = self._payable_lines(refund).account_id
            (suspense | self._payable_lines(refund)).reconcile()
        self._assert_states(bill, 'paid', 'storno')

    def test_form_domain_tracks_vendor_and_purchase_lines(self):
        moves = self.env['account.move']
        form = etree.fromstring(moves.get_view(self.env.ref('account.view_move_form').id)['arch'])
        domain_expression = form.xpath("//field[@name='vataga_storno_bill_id']")[0].get('domain')
        order_line = self._purchase_line()
        same_order = self._vendor_move(purchase_line=order_line)
        same_vendor = self._vendor_move()
        other_vendor = self._vendor_move(partner_id=self.partner_b.id)
        refund = self._vendor_move('in_refund')

        def candidates():
            domain = safe_eval(domain_expression, {
                'id': refund.id,
                'company_id': refund.company_id.id,
                'commercial_partner_id': refund.commercial_partner_id.id,
                'vataga_storno_purchase_ids': refund.vataga_storno_purchase_ids.ids,
            })
            return moves.search(domain)

        self.assertEqual(candidates(), same_order | same_vendor)
        refund.invoice_line_ids.purchase_line_id = order_line
        self.assertEqual(candidates(), same_order)
        refund.invoice_line_ids.purchase_line_id = False
        refund.partner_id = self.partner_b
        self.assertEqual(candidates(), other_vendor)

    def test_bank_matches_are_read_in_batches(self):
        bills = self.env['account.move']
        for _ in range(10):
            bill = self._vendor_move()
            refund = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
            (bill | refund).action_post()
            payment = self._register_payment(bill)
            self._bank_match(payment._seek_for_lines()[0], -100)
            self._bank_match(self._payable_lines(refund), 100)
            bills |= bill

        def read_statuses(records):
            self.env.invalidate_all()
            before = self.cr.sql_log_count
            result = records.read(['vataga_storno_payment_display'])
            self.assertEqual({row['vataga_storno_payment_display'] for row in result}, {'storno'})
            return self.cr.sql_log_count - before

        one_bill_queries = read_statuses(bills.browse(bills.ids[:1]))
        # Let ORM fetch larger prefetch sets while keeping the number of queries bounded.
        self.assertLessEqual(read_statuses(bills), one_bill_queries + 4)

    def test_purchase_line_edits_cannot_leave_an_invalid_storno_link(self):
        shared = self._purchase_line()
        unrelated = self._purchase_line()
        bill = self._vendor_move(purchase_line=shared)
        refund = self._vendor_move('in_refund', purchase_line=shared, vataga_storno_bill_id=bill.id)
        for line in (bill.invoice_line_ids | refund.invoice_line_ids):
            with self.subTest(line=line.id):
                with self.assertRaises(ValidationError), self.cr.savepoint():
                    line.purchase_line_id = unrelated
                self.assertEqual(line.purchase_line_id, shared)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            bill.invoice_line_ids.unlink()
        # A compound update can replace the shared line without losing the valid link.
        vals = bill.invoice_line_ids.copy_data()[0]
        vals.update({'purchase_line_id': shared.id, 'tax_ids': [Command.clear()]})
        bill.write({'invoice_line_ids': [Command.delete(bill.invoice_line_ids.id), Command.create(vals)]})
        self.assertEqual(refund.vataga_storno_bill_id, bill)

    def test_bill_partner_change_and_cancellation_with_linked_refund(self):
        bill = self._vendor_move()
        refund = self._vendor_move('in_refund', vataga_storno_bill_id=bill.id)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            bill.partner_id = self.partner_b
        self.assertEqual(bill.partner_id, self.partner_a)
        (bill | refund).action_post()
        self._bank_match(self._payable_lines(bill), -100)
        self._bank_match(self._payable_lines(refund), 100)
        self._assert_states(bill, 'paid', 'storno')
        bill.button_draft()
        bill.button_cancel()
        self.assertEqual(bill.state, 'cancel')
        self.assertEqual(refund.vataga_storno_bill_id, bill)
        self._assert_states(bill, 'not_paid')
        self._assert_states(refund, 'paid')
        other_refund = self._vendor_move('in_refund')
        with self.assertRaises(ValidationError), self.cr.savepoint():
            other_refund.vataga_storno_bill_id = bill
