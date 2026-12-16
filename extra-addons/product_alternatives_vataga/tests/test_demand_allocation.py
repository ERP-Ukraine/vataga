from odoo import Command, fields
from odoo.tests.common import tagged

from .test_product_analog import TestProductAnalog


@tagged('post_install', '-at_install', 'demand_allocation')
class TestDemandAllocation(TestProductAnalog):
    def _case(self, percentages, quantity=14000, received=None, analog=False, kit=False):
        contracts = [self._create_seller_contract('Allocation %s' % i)
                     for i in range(len(percentages))]
        product = self._create_product('Allocation original')
        analytics = self.ProductAnalytic.browse()
        for contract in contracts:
            analytics |= self._create_sale_demand(product, contract, quantity)
        purchased = product
        if kit:
            purchased = self._create_product('Allocation kit')
            self.MrpBom.create({
                'product_tmpl_id': purchased.product_tmpl_id.id,
                'product_qty': 2,
                'type': 'phantom',
                'bom_line_ids': [Command.create({
                    'product_id': product.id, 'product_qty': 6,
                })],
            })
        if analog:
            substitute = self._create_product('Allocation substitute')
            self._create_analog_line(purchased, substitute)
            purchased = substitute
        distribution = {str(c.id): p for c, p in zip(contracts, percentages)}
        purchase = self.env['purchase.order'].create({
            'partner_id': self.partner.id,
            'seller_contract_id': contracts[0].id,
            'order_line': [Command.create({
                'product_id': purchased.id, 'product_qty': quantity,
                'price_unit': 1, 'analytic_distribution': distribution,
            })],
        })
        purchase.button_confirm()
        if received is None:
            received = quantity
        if received:
            purchase.picking_ids.move_ids.write({'quantity': received, 'picked': True})
            purchase.picking_ids.with_context(skip_backorder=True).button_validate()
        bill = self._create_vendor_bill_from_distribution(
            purchased, distribution, quantity, seller_contract=contracts[0],
            purchase_line=purchase.order_line, post=False,
        )
        # The existing header initializer intentionally populates line analytics;
        # emulate the user editing a line after that initialization.
        bill.invoice_line_ids.analytic_distribution = distribution
        bill.action_post()
        return analytics, contracts, purchase, bill

    def _assert_quantities(self, analytics, invoice, received, demand=14000):
        # Flush/reload stored values: do not manually call report computes.
        self.env.flush_all()
        analytics.invalidate_recordset(['in_invoice', 'qty_received', 'closed', 'demand'])
        for row, inv, rec in zip(analytics, invoice, received):
            self.assertAlmostEqual(row.in_invoice, inv)
            self.assertAlmostEqual(row.qty_received, rec)
            self.assertAlmostEqual(row.demand, demand)
            self.assertAlmostEqual(row.closed, inv / demand)
        self.assertAlmostEqual(sum(analytics.mapped('in_invoice')), sum(invoice))
        self.assertAlmostEqual(sum(analytics.mapped('qty_received')), sum(received))

    def test_allocation_100(self):
        rows, _, _, _ = self._case([100])
        self._assert_quantities(rows, [14000], [14000])

    def test_allocation_50_50(self):
        rows, _, _, _ = self._case([50, 50])
        self._assert_quantities(rows, [7000, 7000], [7000, 7000])

    def test_allocation_70_30(self):
        rows, _, _, _ = self._case([70, 30])
        self._assert_quantities(rows, [9800, 4200], [9800, 4200])

    def test_allocation_50_30_20(self):
        rows, _, _, _ = self._case([50, 30, 20])
        self._assert_quantities(rows, [7000, 4200, 2800], [7000, 4200, 2800])

    def test_allocation_separate_invoice_distribution_and_edits(self):
        rows, contracts, po, bill = self._case([50, 50], received=6000)
        self._assert_quantities(rows, [7000, 7000], [3000, 3000])
        bill.invoice_line_ids.analytic_distribution = {
            str(contracts[0].id): 70, str(contracts[1].id): 30,
        }
        self._assert_quantities(rows, [9800, 4200], [3000, 3000])
        po.order_line.analytic_distribution = {str(contracts[1].id): 100}
        self._assert_quantities(rows, [9800, 4200], [0, 6000])
        bill.invoice_line_ids.analytic_distribution = {str(contracts[1].id): 100}
        self._assert_quantities(rows, [0, 14000], [0, 6000])

    def test_allocation_analog(self):
        rows, _, _, _ = self._case([50, 50], analog=True)
        self._assert_quantities(rows, [7000, 7000], [7000, 7000])

    def test_allocation_kit(self):
        rows, _, _, _ = self._case([70, 30], quantity=10, kit=True, received=4)
        self._assert_quantities(rows, [21, 9], [8.4, 3.6], demand=10)

    def test_allocation_partial_receipt_and_supplier_return(self):
        rows, _, po, _ = self._case([50, 50], received=6000)
        self._assert_quantities(rows, [7000, 7000], [3000, 3000])
        self._create_supplier_return(po, 2000)
        self._assert_quantities(rows, [7000, 7000], [2000, 2000])

    def test_allocation_explicit_reversal(self):
        rows, _, _, bill = self._case([70, 30])
        reversal = bill._reverse_moves([{
            'date': fields.Date.today(), 'invoice_date': fields.Date.today(),
        }], cancel=True)
        if reversal.state == 'draft':
            reversal.action_post()
        self._assert_quantities(rows, [0, 0], [9800, 4200])

    def test_allocation_composite_keys(self):
        rows, contracts, po, bill = self._case([50, 50])
        department = self.env['account.analytic.account'].create({
            'name': 'Other plan department', 'plan_id': self.analytic_plan.id,
        })
        other = self.env['account.analytic.account'].create({
            'name': 'Other plan department 2', 'plan_id': self.analytic_plan.id,
        })
        distribution = {
            '%s,%s' % (contracts[0].id, department.id): 20,
            '%s,%s' % (contracts[0].id, other.id): 50,
            '%s,%s' % (contracts[1].id, department.id): 30,
        }
        po.order_line.analytic_distribution = distribution
        bill.invoice_line_ids.analytic_distribution = distribution
        self._assert_quantities(rows, [9800, 4200], [9800, 4200])

    def test_allocation_header_fallback_and_line_priority(self):
        rows, contracts, po, bill = self._case([50, 50])
        po.order_line.analytic_distribution = False
        bill.invoice_line_ids.analytic_distribution = False
        self._assert_quantities(rows, [14000, 0], [14000, 0])
        po.order_line.analytic_distribution = {str(contracts[1].id): 100}
        bill.invoice_line_ids.analytic_distribution = {str(contracts[1].id): 100}
        self._assert_quantities(rows, [0, 14000], [0, 14000])

    def test_allocation_uom_and_fraction(self):
        rows, contracts, po, bill = self._case([50, 50], quantity=1)
        dozen = self.env.ref('uom.product_uom_dozen')
        # One dozen is 12 units. Weighting must happen without rounding to units.
        bill.invoice_line_ids.write({'product_uom_id': dozen.id, 'quantity': 1})
        self._assert_quantities(rows, [6, 6], [0.5, 0.5], demand=1)

    def test_allocation_recompute_dry_run_and_idempotence(self):
        rows, _, _, _ = self._case([50, 50])
        self.env.flush_all()
        rows.write({'in_invoice': 14000, 'closed': 1})
        result = self.ProductAnalytic._recompute_demand_allocations(
            [('id', 'in', rows.ids)], batch_size=1,
        )
        self.assertEqual(result['changed'], 2)
        rows.invalidate_recordset()
        self.assertEqual(rows.mapped('in_invoice'), [14000, 14000])
        self.ProductAnalytic._recompute_demand_allocations(
            [('id', 'in', rows.ids)], batch_size=1, dry_run=False,
        )
        self._assert_quantities(rows, [7000, 7000], [7000, 7000])
        result = self.ProductAnalytic._recompute_demand_allocations(
            [('id', 'in', rows.ids)], dry_run=False,
        )
        self.assertEqual(result['changed'], 0)
