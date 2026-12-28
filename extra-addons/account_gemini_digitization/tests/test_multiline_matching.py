"""Database regressions: mocked recognition, real parser/search/matcher/apply."""
import base64
import json
import logging
from unittest.mock import patch

import requests

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from ..services.gemini_client import GeminiClient
from ..services.product_matcher import ProductMatcher
from ..services.response_parser import ResponseParser


_logger = logging.getLogger(__name__)
RED = 'Квадратна клема акумулятора 120 А, червона'
BLACK = 'Квадратна клема акумулятора 120 А, чорна'


@tagged('post_install', '-at_install')
class TestMultilineMatching(AccountTestInvoicingCommon):
    @classmethod
    def setup_company_data(cls, company_name, **kwargs):
        # account_vataga forbids underscores in partner/company names.
        return super().setup_company_data(company_name.replace('_', ' '), **kwargs)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.env['res.partner'].create({'name': 'Multiline OCR vendor'})
        cls.tax = cls.env['account.tax'].create({
            'name': 'OCR purchase VAT 20%', 'amount': 20,
            'type_tax_use': 'purchase', 'price_include': False,
        })
        cls.red = cls._product(RED, 'OCR-RED')
        cls.black = cls._product(BLACK, 'OCR-BLACK')
        cls.bundle = cls._product(RED + ' + чорна, комплект', 'OCR-KIT')
        cls.other = cls._product('Прецизійний термодатчик PT1000', 'OCR-SENSOR')
        for product in (cls.red, cls.black, cls.bundle):
            cls.env['product.supplierinfo'].create({
                'partner_id': cls.vendor.id,
                'product_tmpl_id': product.product_tmpl_id.id,
                'product_id': product.id,
                'min_qty': 1,
            })

    @classmethod
    def _product(cls, name, code):
        return cls.env['product.product'].create({
            'name': name, 'default_code': code, 'purchase_ok': True,
            'supplier_taxes_id': [Command.set(cls.tax.ids)],
        })

    def setUp(self):
        super().setUp()
        guard = patch.object(requests, 'post', side_effect=AssertionError('Unexpected Gemini HTTP request'))
        guard.start()
        self.addCleanup(guard.stop)
        self.matcher = ProductMatcher(self.env)

    def _job(self, names, codes=None, mode='full_bill', existing=None, response_values=None, automatic=False):
        if mode in ('full_purchase', 'partial_purchase'):
            document = existing or self.env['purchase.order'].create({'partner_id': self.vendor.id})
            link = {'purchase_order_id': document.id, 'res_model': 'purchase.order'}
        else:
            document = existing or self.env['account.move'].create({
                'move_type': 'in_invoice', 'partner_id': self.vendor.id,
            })
            link = {'move_id': document.id, 'res_model': 'account.move'}
        job = self.env['account.gemini.digitization.job'].create(dict(link, **{
            'name': 'Multiline OCR regression', 'mode': mode,
            'res_id': document.id,
            'partner_id': self.vendor.id,
        }))
        response = {
            'invoice_number': 'OCR-1379', 'invoice_date': '2026-12-03',
            'untaxed_amount': 213320 * len(names),
            'tax_amount': 42664 * len(names),
            'total_amount': 255984 * len(names), 'price_tax_mode': 'excluded',
            'lines': [{
                'supplier_product_name': name, 'description': name,
                'supplier_product_code': (codes or [False] * len(names))[i],
                'quantity': 2000, 'price_unit_without_tax': 106.660,
                'tax_rate': 20, 'price_tax_mode': 'excluded',
                'line_subtotal_without_tax': 213320,
                'line_tax_amount': 42664, 'line_total_with_tax': 255984,
                'source_columns': 'Ціна без ПДВ', 'confidence': 0.99,
            } for i, name in enumerate(names)],
        }
        response.update(response_values or {})
        with patch.object(GeminiClient, 'recognize', return_value=response) as recognize:
            if automatic:
                result = job.run_automatic_pipeline()
                self.assertEqual(result['status'], 'applied', result)
            else:
                job.action_process()
        recognize.assert_called_once()
        self.assertEqual(len(job.line_ids), len(names))
        for line in job.line_ids:
            _logger.info('OCR regression row=%s status=%s product=%s score=%s method=%s\n%s',
                         line.supplier_product_name, line.match_status,
                         line.matched_product_id.default_code, line.match_score,
                         line.match_method, line.match_note)
        return job

    def _assert_products(self, job, products):
        self.assertEqual(job.line_ids.mapped('match_status'), ['matched'] * len(products))
        self.assertEqual([line.matched_product_id.id for line in job.line_ids], [p.id for p in products])

    def test_single_line_with_other_colors_in_catalog(self):
        self._assert_products(self._job([RED]), [self.red])

    def test_two_lines(self):
        self._assert_products(self._job([RED, BLACK]), [self.red, self.black])

    def test_reverse_order(self):
        self._assert_products(self._job([BLACK, RED]), [self.black, self.red])

    def test_bundle_cannot_replace_individual(self):
        job = self._job([RED, BLACK])
        for line in job.line_ids:
            candidate = self.matcher._score_product_strict(line, self.bundle, self.vendor)
            self.assertLess(candidate['score'], ProductMatcher.CANDIDATE_THRESHOLD)
        self._assert_products(job, [self.red, self.black])

    def test_missing_color_is_ambiguous_and_not_applied(self):
        job = self._job(['Квадратна клема акумулятора 120 А'])
        self.assertEqual(job.line_ids.match_status, 'ambiguous')
        job.action_apply()
        self.assertFalse(job.move_id.invoice_line_ids)

    def test_repeated_rows_remain_separate(self):
        job = self._job([RED, RED, BLACK])
        self._assert_products(job, [self.red, self.red, self.black])
        job.action_apply()
        self.assertEqual(len(job.move_id.invoice_line_ids), 3)
        self.assertEqual([line.product_id.id for line in job.move_id.invoice_line_ids],
                         [self.red.id, self.red.id, self.black.id])

    def test_three_lines(self):
        self._assert_products(self._job([RED, self.other.name, BLACK]),
                              [self.red, self.other, self.black])

    def test_exact_articles(self):
        job = self._job(['Невідомий виріб', 'Невідомий виріб'],
                        codes=[self.red.default_code, self.black.default_code])
        self._assert_products(job, [self.red, self.black])
        self.assertEqual(job.line_ids.mapped('match_method'), ['default_code_exact'] * 2)

    def test_supplier_article(self):
        self.env['product.supplierinfo'].create({
            'partner_id': self.vendor.id, 'product_tmpl_id': self.red.product_tmpl_id.id,
            'product_id': self.red.id, 'product_code': 'VENDOR-ABC-987',
        })
        self._assert_products(self._job(['Клема'], codes=['VENDOR-ABC-987']), [self.red])

    def test_rephrased_color(self):
        self._assert_products(self._job(['Червона квадратна клема акумулятора 120 А']), [self.red])

    def test_history_cannot_override_color_conflict(self):
        history = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.vendor.id,
            'invoice_line_ids': [Command.create({
                'product_id': self.black.id, 'name': RED, 'quantity': 2000, 'price_unit': 106.66,
            })],
        })
        job = self._job([RED])
        candidate = self.matcher._score_product_strict(job.line_ids, self.black, self.vendor)
        self.assertLess(candidate['score'], ProductMatcher.CANDIDATE_THRESHOLD)
        self.assertTrue(history.invoice_line_ids)
        self._assert_products(job, [self.red])

    def test_vendor_history_supports_reworded_name(self):
        alias = 'Клемний контакт акумулятора квадратний 120 А, червоний'
        self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.vendor.id,
            'invoice_line_ids': [Command.create({
                'product_id': self.red.id, 'name': alias, 'quantity': 2000, 'price_unit': 106.66,
            })],
        })
        job = self._job([alias])
        self._assert_products(job, [self.red])
        candidate = self.matcher._score_product_strict(job.line_ids, self.red, self.vendor)
        self.assertEqual(candidate['history_name_details']['match_type'], 'exact')

    def test_assignment_cannot_promote_runner_up_by_elimination(self):
        job = self._job([RED, BLACK])
        a, b = job.line_ids
        results = {
            a.id: {'line': a, 'candidates': [
                {'product': self.red, 'score': 1., 'method': 'default_code_exact'}]},
            b.id: {'line': b, 'candidates': [
                {'product': self.red, 'score': .99, 'method': 'product_name_similarity'},
                {'product': self.black, 'score': .98, 'method': 'product_name_similarity'}]},
        }
        self.matcher._write_full_document_assignment_results(results)
        self.assertEqual(b.match_status, 'ambiguous')
        self.assertFalse(b.matched_product_id)

    def test_gap_threshold_is_preserved(self):
        def c(score):
            return {'product': self.red, 'score': score}
        self.assertFalse(self.matcher._can_match_best_gap([c(.89)], True))
        self.assertFalse(self.matcher._can_match_best_gap([c(.99), c(.97)], True))
        self.assertTrue(self.matcher._can_match_best_gap([c(.99), c(.90)], True))

    def test_partial_bill_preserves_existing_line_ids(self):
        move = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.vendor.id,
            'invoice_line_ids': [Command.create({
                'product_id': p.id, 'name': p.name, 'quantity': 1, 'price_unit': 1,
            }) for p in (self.red, self.black)],
        })
        original_ids = move.invoice_line_ids.ids
        job = self._job([RED, BLACK], mode='partial_bill', existing=move)
        self.assertEqual(set(job.line_ids.mapped('move_line_id').ids), set(original_ids))
        job.action_apply()
        self.assertEqual(move.invoice_line_ids.ids, original_ids)
        self.assertEqual(move.invoice_line_ids.mapped('quantity'), [2000., 2000.])

    def test_full_bill_apply_amounts_and_line_count(self):
        job = self._job([RED, BLACK])
        self._assert_products(job, [self.red, self.black])
        job.action_apply()
        move = job.move_id
        self.assertEqual(len(move.invoice_line_ids), 2)
        self.assertEqual(move.invoice_line_ids.mapped('quantity'), [2000., 2000.])
        self.assertEqual(move.invoice_line_ids.mapped('price_unit'), [106.66, 106.66])
        self.assertAlmostEqual(move.amount_untaxed, 426640, places=2)
        self.assertAlmostEqual(move.amount_tax, 85328, places=2)
        self.assertAlmostEqual(move.amount_total, 511968, places=2)

    def test_automatic_pipeline_applies_both_rows(self):
        job = self._job([RED, BLACK], automatic=True)
        self.assertEqual(len(job.move_id.invoice_line_ids), 2)
        self.assertAlmostEqual(job.move_id.amount_total, 511968, places=2)

    def test_full_purchase_uses_same_identity_matching(self):
        job = self._job([BLACK, RED, RED], mode='full_purchase')
        self._assert_products(job, [self.black, self.red, self.red])
        job.action_apply()
        self.assertEqual(len(job.purchase_order_id.order_line), 3)

    def test_partial_purchase_preserves_existing_line_ids(self):
        order = self.env['purchase.order'].create({
            'partner_id': self.vendor.id,
            'order_line': [Command.create({
                'product_id': p.id, 'name': p.name, 'product_qty': 1,
                'price_unit': 1, 'product_uom': p.uom_po_id.id,
            }) for p in (self.red, self.black)],
        })
        original_ids = order.order_line.ids
        job = self._job([RED, BLACK], mode='partial_purchase', existing=order)
        self.assertEqual(set(job.line_ids.mapped('purchase_order_line_id').ids), set(original_ids))
        job.action_apply()
        self.assertEqual(order.order_line.ids, original_ids)
        self.assertEqual(order.order_line.mapped('product_qty'), [2000., 2000.])

    def test_missing_included_tax_prevents_apply(self):
        job = self._job([RED])
        job.line_ids.write({'price_tax_mode': 'included'})
        job.action_apply()
        self.assertFalse(job.move_id.invoice_line_ids)

    def test_parser_preserves_duplicate_rows(self):
        response = {'lines': [{'supplier_product_name': RED, 'quantity': 2000},
                              {'supplier_product_name': RED, 'quantity': 2000}]}
        parsed = ResponseParser().parse(response)
        self.assertEqual(len(parsed['lines']), 2)
        self.assertEqual([line['sequence'] for line in parsed['lines']], [10, 20])

    def test_characteristic_conflicts(self):
        for name, wrong_name in (
            ('Квадратна клема акумулятора 120 A red', 'Квадратна клема акумулятора 150 A red'),
            ('Герметичний корпус 100x80x20 mm', 'Герметичний корпус 100x80x40 mm'),
            ('Precision controller ZXQ-500', 'Precision controller ZXQ-700'),
            ('Industrial blue connector 120A', 'Industrial white connector 120A'),
        ):
            with self.subTest(name=name):
                product = self._product(wrong_name, 'OCR-WRONG')
                job = self._job([name])
                candidate = self.matcher._score_product_strict(job.line_ids, product, self.vendor)
                self.assertLess(candidate['score'], ProductMatcher.CANDIDATE_THRESHOLD)

    def test_included_tax_second_document(self):
        self.env['account.tax'].create({
            'name': 'OCR included purchase VAT 20%', 'amount': 20,
            'type_tax_use': 'purchase', 'price_include': True,
        })
        names = ['підвищувальний перетворювач напруги 12V/24V to 48V 10A 480W DC DC',
                 'понижувальний перетворювач напруги 48V 60V 72V to 24V 20A 480W DC DC']
        products = [self._product(name, 'OCR-CONVERTER-%s' % i) for i, name in enumerate(names)]
        rows = []
        for i, (name, qty, price, total) in enumerate(zip(
            names, [270, 470], [1549.90, 1475.01], [418473., 693254.70],
        ), start=1):
            rows.append({
                'supplier_product_name': name, 'description': name,
                'supplier_product_code': '2611720/%s' % i,
                'quantity': qty, 'price_tax_mode': 'included',
                'price_unit_with_tax': price, 'line_total_with_tax': total,
                'tax_rate': 20, 'source_columns': 'Ціна з ПДВ; Сума з ПДВ',
            })
        job = self._job(names, response_values={
            'price_tax_mode': 'included', 'lines': rows,
            'total_amount': 1111727.70, 'tax_amount': 185287.95,
            'untaxed_amount': 926439.75,
        })
        self._assert_products(job, products)
        job.action_apply()
        self.assertEqual(len(job.move_id.invoice_line_ids), 2)
        self.assertAlmostEqual(job.move_id.amount_total, 1111727.70, places=2)

    def _diagnostic_attempt(self, job):
        move = job.move_id
        response = job.raw_response_json
        job._unlink_temporary_job()
        self.env['ir.attachment'].create({
            'name': 'diagnostic.pdf', 'mimetype': 'application/pdf',
            'datas': base64.b64encode(b'%PDF-test'),
            'res_model': 'account.move', 'res_id': move.id,
        })
        with patch.object(GeminiClient, 'recognize', return_value=response):
            action = move.action_create_gemini_digitization_job()
        self.assertFalse(self.env['account.gemini.digitization.job'].search([('move_id', '=', move.id)]))
        return move, action, json.loads(move.gemini_last_diagnostic) if move.gemini_last_diagnostic else None

    def _use_real_catalog_names(self):
        self.red.name = 'Клема червона 120А + кришка RHT-FM6-EB-3037-120A-C-R'
        self.black.name = 'Клема чорна 120А + кришка RHT-FM6-EB-3037-120A-C-B'
        self.bundle.name = 'Корпусна прохідна клема з кришкою CF 120 А (червона та чорна)'

    def test_real_catalog_discovery(self):
        self._use_real_catalog_names()
        job = self._job([RED, BLACK])
        for line, product in zip(job.line_ids, (self.red, self.black)):
            self.assertIn(product, self.matcher._find_full_bill_products(line, self.vendor))

    def test_real_catalog_scores_and_apply(self):
        self._use_real_catalog_names()
        job = self._job([RED, BLACK])
        self._assert_products(job, [self.red, self.black])
        for line, product in zip(job.line_ids, (self.red, self.black)):
            candidate = self.matcher._score_product_strict(line, product, self.vendor)
            self.assertGreaterEqual(candidate['score'], ProductMatcher.MATCHED_THRESHOLD)
        job.action_apply()
        self.assertEqual(len(job.move_id.invoice_line_ids), 2)
        self.assertAlmostEqual(job.move_id.amount_total, 511968, places=2)

    def test_real_catalog_reverse_and_duplicates(self):
        self._use_real_catalog_names()
        job = self._job([BLACK, RED, RED])
        self._assert_products(job, [self.black, self.red, self.red])
        job.action_apply()
        self.assertEqual(len(job.move_id.invoice_line_ids), 3)

    def test_real_catalog_same_color_models_remain_ambiguous(self):
        self._use_real_catalog_names()
        sibling = self._product('Клема червона 120А + кришка OTHER-MODEL-50', 'OCR-SIBLING')
        self.env['product.supplierinfo'].create({
            'partner_id': self.vendor.id, 'product_tmpl_id': sibling.product_tmpl_id.id,
            'product_id': sibling.id,
        })
        job = self._job([RED])
        self.assertEqual(job.line_ids.match_status, 'ambiguous')
        self.assertFalse(job.line_ids.matched_product_id)

    def test_real_catalog_missing_color_not_guessed(self):
        self._use_real_catalog_names()
        job = self._job(['Квадратна клема акумулятора 120 А'])
        self.assertNotEqual(job.line_ids.match_status, 'matched')

    def test_real_catalog_does_not_depend_on_history(self):
        self._use_real_catalog_names()
        with patch.object(ProductMatcher, '_find_historical_name_move_lines', return_value=[]), \
                patch.object(ProductMatcher, '_find_historical_move_lines', return_value=[]):
            self._assert_products(self._job([RED, BLACK]), [self.red, self.black])

    def test_real_catalog_type_and_vendor_are_required(self):
        self._use_real_catalog_names()
        job = self._job([RED])
        line = job.line_ids
        self.assertEqual(self.matcher._score_vendor_name_characteristics(line, self.red, False), 0)
        wrong = self._product('Корпус квадратна червона 120 А для акумулятора', 'OCR-WRONG-TYPE')
        self.env['product.supplierinfo'].create({
            'partner_id': self.vendor.id, 'product_tmpl_id': wrong.product_tmpl_id.id,
            'product_id': wrong.id,
        })
        self.assertEqual(self.matcher._score_vendor_name_characteristics(line, wrong, self.vendor), 0)
        wrong.name = 'Клема червона 120А модифікований виріб'
        self.assertEqual(self.matcher._score_vendor_name_characteristics(line, wrong, self.vendor), 0)
        line.supplier_product_name = 'Кришка червона 120 А'
        line.description = line.supplier_product_name
        self.assertEqual(self.matcher._score_vendor_name_characteristics(line, self.red, self.vendor), 0)

    def test_real_catalog_headers_do_not_choose_services(self):
        self._use_real_catalog_names()
        self._product('Послуги ремонту', 'OCR-SERVICE')
        self._product('Кріплення акумулятора для FPV', 'OCR-HOLDER')
        job = self._job([RED, BLACK])
        job.line_ids.write({'source_columns': 'Товари (роботи, послуги); Кількість; Ціна без ПДВ; Сума без ПДВ'})
        self.matcher.match_job(job)
        self._assert_products(job, [self.red, self.black])

    def test_diagnostic_survives_ambiguous_job_cleanup(self):
        move, action, report = self._diagnostic_attempt(self._job(['Квадратна клема акумулятора 120 А']))
        self.assertEqual(report['gemini_line_count'], 1)
        self.assertEqual(report['normalized_line_count'], 1)
        self.assertEqual(report['outcome'], 'nothing_applied')
        row = report['rows'][0]
        self.assertEqual(row['match_status'], 'ambiguous')
        self.assertEqual(row['quantity'], 2000)
        self.assertEqual(row['price_unit'], 106.66)
        self.assertEqual(row['tax_rate'], 20)
        self.assertEqual(row['validation'], {'quantity': 'pass', 'price': 'pass', 'tax': 'not_checked'})
        self.assertEqual(row['apply']['stage'], 'candidate_validation')
        self.assertIn('confidently matched', row['apply']['reason'])
        self.assertTrue(row['candidates'])
        for candidate in row['candidates']:
            self.assertIn('id', candidate)
            self.assertIn('score', candidate)
            self.assertIn('method', candidate)
            self.assertNotIn('name', candidate)
        self.assertFalse(move.invoice_line_ids)

    def test_diagnostic_records_tax_rejection(self):
        job = self._job([RED])
        response = dict(job.raw_response_json)
        response['lines'][0]['price_tax_mode'] = 'included'
        response['lines'][0]['price_unit_with_tax'] = 127.992
        response['price_tax_mode'] = 'included'
        job.raw_response_json = response
        move, action, report = self._diagnostic_attempt(job)
        row = report['rows'][0]
        self.assertEqual(row['match_status'], 'matched')
        self.assertEqual(row['selected_product_id'], self.red.id)
        self.assertEqual(row['apply']['stage'], 'tax_selection')
        self.assertEqual(row['validation']['tax'], 'fail')
        self.assertFalse(move.invoice_line_ids)

    def test_diagnostic_records_partial_apply(self):
        move, action, report = self._diagnostic_attempt(self._job([RED, 'Unrecognizable widget unknown']))
        self.assertEqual(report['outcome'], 'partial_applied')
        self.assertEqual(len(report['rows']), 2)
        self.assertEqual(report['rows'][0]['apply']['stage'], 'ready')
        self.assertEqual(report['rows'][0]['validation']['tax'], 'pass')
        self.assertEqual(report['rows'][1]['apply']['result'], 'rejected')
        self.assertEqual(len(move.invoice_line_ids), 1)

    def test_success_clears_old_diagnostic_without_chatter(self):
        job = self._job([RED, BLACK])
        job.move_id.gemini_last_diagnostic = 'old failure'
        move, action, report = self._diagnostic_attempt(job)
        self.assertFalse(report)
        self.assertFalse(move.gemini_last_diagnostic)
        self.assertFalse(move.message_ids.filtered(lambda m: 'Gemini OCR —' in str(m.body)))
        self.assertEqual(len(move.invoice_line_ids), 2)

    def test_diagnostic_excludes_transport_data_and_personal_details(self):
        self.env['ir.config_parameter'].sudo().set_param('account_gemini_digitization.gemini_api_key', 'test-secret-key')
        job = self._job(['Unknown item test-secret-key test@example.com Bearer private-token'])
        response = dict(job.raw_response_json)
        response.update({'prompt': 'private-prompt', 'pdf': 'private-pdf', 'vendor_email': 'private@example.com'})
        job.raw_response_json = response
        move, action, report = self._diagnostic_attempt(job)
        value = move.gemini_last_diagnostic
        for private in ('test-secret-key', 'test@example.com', 'private-token', 'private-prompt', 'private-pdf', 'private@example.com'):
            self.assertNotIn(private, value)

    def test_diagnostic_field_is_restricted(self):
        user = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'OCR accounting user', 'login': 'ocr-accounting-test',
            'groups_id': [Command.set(self.env.ref('account.group_account_invoice').ids)],
        })
        move = self._job([RED]).move_id
        self.assertTrue(move.with_user(user).read(['name']))
        self.assertNotIn('gemini_last_diagnostic', move.with_user(user).fields_get(['gemini_last_diagnostic']))
        with self.assertRaises(AccessError):
            move.with_user(user).read(['gemini_last_diagnostic'])
