"""Reader/projection unit contracts; staging proves the ERP-UA totals separately."""
from datetime import date
from types import SimpleNamespace
import unittest

from test_v14_operations import progress
from odoo.tools.float_utils import float_compare


class Records:
    def __init__(self, items=(), fields=None, allowed=True):
        self.items, self._fields, self.allowed = list(items), fields or {}, allowed

    def __bool__(self):
        return bool(self.items)

    def __iter__(self):
        return iter(self.items)

    @property
    def ids(self):
        return [item.id for item in self.items]

    def __getattr__(self, name):
        combined = {}
        for item in self.items:
            for relation in getattr(item, name).items:
                combined[relation.id] = relation
        return Records(combined.values())

    def mapped(self, name):
        return [getattr(item, name) for item in self.items]

    def filtered(self, predicate):
        return Records(item for item in self.items if predicate(item))

    def browse(self):
        return Records()

    def search(self, domain):
        ids = next(value for field, operator, value in domain if field == 'id')
        return Records(item for item in self.items if item.id in ids)

    def check_access_rights(self, *args, **kwargs):
        return self.allowed

    def check_field_access_rights(self, *args):
        return []


class TestPrebillAdvances(unittest.TestCase):
    def fixture(self, amount=20, total=43.2, matched=False, manual=False, native_amount=None,
                payment_read=True, payment_visible=True, statement_visible=True, statement=False):
        bank = SimpleNamespace(id=70, date=date(2026, 12, 19))
        statement_records = Records([bank] if statement else [])
        payment = SimpleNamespace(id=80, date=date(2026, 12, 17), is_matched=matched,
                                  reconciled_statement_line_ids=statement_records)
        line = SimpleNamespace(id=90, balance=amount, payment_id=Records([payment]),
                               statement_line_id=Records())
        lines = Records([line])
        currency = SimpleNamespace(rounding=0.01, compare_amounts=lambda a, b:
            float_compare(a, b, precision_rounding=0.01))
        order = SimpleNamespace(id=10, advance_move_line_ids=lines, amount_total=total,
            advance_total_amount=amount,
            advance_total_converted_amount=amount if native_amount is None else native_amount,
            purchase_advances=Records([SimpleNamespace(id=1)] if manual else []),
            currency_id=currency, company_id=SimpleNamespace(currency_id=currency))
        fields = dict.fromkeys(['advance_move_line_ids', 'advance_total_amount',
                                'advance_total_converted_amount', 'purchase_advances'])
        orders = Records([order], fields=fields)
        models = {'account.move.line': lines,
                  'account.payment': Records([payment] if payment_visible else [], allowed=payment_read),
                  'account.bank.statement.line': Records([bank] if statement_visible else [])}
        class Environment(dict):
            companies = SimpleNamespace(ids=[1])
        adapter = SimpleNamespace(env=Environment(models))
        return adapter, orders

    def project(self, **kwargs):
        adapter, orders = self.fixture(**kwargs)
        return progress.ApprovalProductLine._vataga_visible_prebill_advances(adapter, orders)

    def test_partial_prebill_has_actual_posted_payment_date(self):
        self.assertEqual(self.project(), {10: ('partial', date(2026, 12, 17))})

    def test_full_unmatched_payment_is_in_payment_not_paid(self):
        self.assertEqual(self.project(amount=43.2), {10: ('in_payment', date(2026, 12, 17))})

    def test_bank_matched_full_payment_uses_statement_date(self):
        self.assertEqual(self.project(amount=43.2, matched=True, statement=True),
                         {10: ('paid', date(2026, 12, 19))})

    def test_direct_posted_statement_without_payment_uses_statement_date(self):
        adapter, orders = self.fixture()
        ledger = orders.items[0].advance_move_line_ids.items[0]
        ledger.payment_id = Records()
        ledger.statement_line_id = adapter.env['account.bank.statement.line']
        self.assertEqual(progress.ApprovalProductLine._vataga_visible_prebill_advances(adapter, orders),
                         {10: ('partial', date(2026, 12, 19))})

    def test_manual_totals_and_unreadable_ledger_never_declare_paid(self):
        for options in ({'manual': True}, {'native_amount': 60}, {'payment_read': False},
                        {'payment_visible': False}, {'statement': True, 'statement_visible': False}):
            with self.subTest(options=options):
                self.assertEqual(self.project(**options), {10: None})

    def test_zero_or_negative_net_amount_does_not_declare_payment(self):
        for amount in (0, -20):
            self.assertEqual(self.project(amount=amount), {10: None})

    def test_unknown_payment_identity_is_not_inferred_from_ledger_date(self):
        adapter, orders = self.fixture()
        orders.items[0].advance_move_line_ids.items[0].payment_id = Records()
        self.assertEqual(progress.ApprovalProductLine._vataga_visible_prebill_advances(adapter, orders), {10: None})

    def test_native_conversion_supplies_po_currency_amount(self):
        adapter, orders = self.fixture(amount=800)
        # Actual staging USD experiment: total_amount is PO currency;
        # converted_amount and AML.balance are company currency.
        orders.items[0].advance_total_amount = 20
        self.assertEqual(progress.ApprovalProductLine._vataga_visible_prebill_advances(adapter, orders),
                         {10: ('partial', date(2026, 12, 17))})

    def test_standard_odoo_without_erp_fields_keeps_native_path(self):
        adapter, orders = self.fixture()
        orders._fields = {}
        self.assertEqual(progress.ApprovalProductLine._vataga_visible_prebill_advances(adapter, orders), {})

    def test_optional_dependencies_follow_actual_registry_fields(self):
        adapter, orders = self.fixture()
        native = progress.progress_dependencies(SimpleNamespace(env={'purchase.order': Records()}))
        erpu = progress.progress_dependencies(SimpleNamespace(env={'purchase.order': orders}))
        self.assertTrue(set(native) < set(erpu))
        self.assertIn('purchase_order_line_id.order_id.advance_total_amount', erpu)
        self.assertIn('approval_request_id.vataga_origin_purchase_order_ids.advance_move_line_ids.payment_id.date', erpu)
        self.assertFalse(any('advance_' in name for name in native))


if __name__ == '__main__':
    unittest.main()
