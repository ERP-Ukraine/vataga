import os
import runpy
from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

from ..models.quality_check import QualityCheck
from ..models.quality_check_sample import AUTOMATIC_SAMPLE_INITIALIZATION
from ..models.stock_quarantine import QUARANTINE_CONTEXT, QUARANTINE_OPERATION
from ..models.collective_mrb import mrb_context


@tagged('post_install', '-at_install')
class TestQualityCheckMeasurementMatrix(TransactionCase):
    def test_stage_c_analysis_handoff_unknown_cause_before_decision_then_board_prepares(self):
        production, check, quarantine, stock = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        inspector = self._stage_c_user('analysis-inspector-%s' % production.id, ['quality.group_quality_user'])
        coordinator = self._stage_c_user('analysis-coordinator-%s' % production.id, ['quality.group_quality_manager'])
        board = self._stage_c_user('analysis-board-%s' % production.id,
            ['quality_vataga.group_quality_board_approval', 'stock.group_stock_user', 'mrp.group_mrp_user'])
        other = self._stage_c_user('analysis-other-%s' % production.id, ['quality_vataga.group_quality_board_approval'])
        category = self.env['approval.category'].create({'name': 'UI93 analysis unanimous',
            'company_id': production.company_id.id, 'approval_minimum': 2, 'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True}) for user in board | other]})
        team = self.env['quality.alert.team'].create({'name': 'UI93 technical board', 'quality_mrb_category_id': category.id})
        alert.with_user(inspector).write({'team_id': team.id, 'production_analysis_reason': 'Причину ще не встановлено; потрібен аналіз техради.'})
        self.assertFalse(alert.reason_id)
        self.assertFalse(alert.decision_type)
        for _ in range(2):
            alert.with_user(inspector).action_escalate_production_analysis()
        self.assertEqual(alert.production_route, 'board')
        self.assertEqual(len(alert.production_decision_ids.filtered(lambda event: event.event == 'escalated')), 1)
        self.assertFalse(alert.quality_mrb_request_id)
        self.assertFalse(alert.production_current_decision_id)
        self.assertFalse(alert.production_residual_operation_ids)
        # Critical analysis can precede assigning an executor; no ordinary master is invented.
        alert.with_user(coordinator).write({'approval_user_id': board.id, 'production_assignment_reason': 'Призначено учасника техради для рішення та виконання.'})
        alert.with_user(board).write({'production_case_proposal': 'scrap', 'decision_reason': 'Документований висновок аналізу техради.'})
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(other).write({'production_case_proposal': 'unbuild'})
        alert.with_user(board).action_send_for_board_approval()
        self.assertEqual(len(alert.quality_mrb_request_id.approver_ids), 2)
        self.assertFalse(alert.is_approved)
        self.assertEqual(check.quality_state, 'fail')
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, quarantine, lot_id=check.lot_id), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=check.lot_id), 3)
        original = alert.quality_mrb_request_id
        with self.assertRaises(UserError), self.cr.savepoint():
            original.with_user(board).action_approve()
        self.env['quality.mrb.return'].with_user(coordinator).create({
            'request_id': original.id, 'mode': 'revise', 'reason': 'Додати результати аналізу.'}).action_confirm()
        for empty in ('', '<p><br></p>', '<p>&nbsp;</p>'):
            alert.with_user(board).write({'action_corrective': empty})
            with self.assertRaises(UserError):
                alert._require_production_decision_basis()
        analysis = '<p>Перевірено обладнання та протоколи. Причину не встановлено; безпечне рішення — списати лише 2 утримані вироби.</p>'
        alert.with_user(board).write({'action_corrective': analysis})
        alert.with_user(board).action_send_for_board_approval()
        request = alert.quality_mrb_request_id
        self.assertNotEqual(request, original)
        self.assertTrue(original.quality_mrb_invalidated_at)
        self.assertIn('action_corrective', request.quality_mrb_snapshot)
        self.assertIn('Перевірено обладнання', request.reason)
        request.with_user(board).action_approve()
        self.assertFalse(alert.is_approved, 'One vote must not authorize execution')
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(board).write({'action_corrective': '<p>Змінено після першого голосу.</p>'})
        voted = request
        self.env['quality.mrb.return'].with_user(coordinator).create({
            'request_id': voted.id, 'mode': 'revise', 'reason': 'Уточнено результати аналізу.'}).action_confirm()
        alert.with_user(board).write({'action_corrective': analysis + '<p>Додатковий огляд завершено.</p>'})
        alert.with_user(board).action_send_for_board_approval()
        request = alert.quality_mrb_request_id
        self.assertTrue(voted.quality_mrb_invalidated_at)
        self.assertEqual(voted.approver_ids.filtered(lambda row: row.user_id == board).status, 'approved')
        request.with_user(other).action_approve()
        self.assertFalse(alert.is_approved, 'A previous revision vote must not be inherited')
        request.with_user(board).action_approve()
        self.assertTrue(alert.is_approved)
        self.assertFalse(alert.reason_id, 'Unknown cause must not be replaced by a fictitious reason')
        self.assertIn('Першопричину не встановлено', alert.production_current_decision_id.reason)
        self.assertIn('Перевірено обладнання', alert.production_current_decision_id.reason)
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(board).write({'action_corrective': '<p>Змінено після погодження.</p>'})
        self.assertEqual(check.quality_state, 'fail')
        self.assertFalse(alert.production_residual_operation_ids)

    def test_stage_c_analysis_handoff_requires_reason_and_configured_council(self):
        production, check, quarantine, stock = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        inspector = self._stage_c_user('analysis-invalid-%s' % production.id, ['quality.group_quality_user'])
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(inspector).action_escalate_production_analysis()
        alert.with_user(inspector).write({'production_analysis_reason': 'Потрібен додатковий аналіз.'})
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(inspector).action_escalate_production_analysis()
        self.assertEqual(alert.production_route, 'unclassified')
        self.assertFalse(alert.production_decision_ids)
        self.assertFalse(alert.quality_mrb_request_id)
        self.assertEqual(check.quality_state, 'fail')

    def test_stage_c_analysis_handoff_ordinary_still_requires_known_cause(self):
        _production, check, _q, _s, alert, _coordinator, master, _executor = self._stage_c_ordinary()
        alert.with_user(master).write({'reason_id': False,
            'action_corrective': '<p>Аналіз сам по собі не замінює першопричину звичайного браку.</p>'})
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(master).action_confirm_ordinary_production()
        self.assertFalse(alert.production_current_decision_id)
        self.assertEqual(check.quality_state, 'fail')

    def test_stage_c_analysis_handoff_preserves_known_cause_pre_upgrade_snapshot(self):
        _p, _c, _q, _s, alert, coordinator, master, _executor = self._stage_c_ordinary()
        board = self._stage_c_user('analysis-legacy-first', ['quality_vataga.group_quality_board_approval'])
        other = self._stage_c_user('analysis-legacy-second', ['quality_vataga.group_quality_board_approval'])
        category = self.env['approval.category'].create({'name': 'UI93 historical unanimous',
            'company_id': alert.company_id.id, 'approval_minimum': 2, 'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True}) for user in board | other]})
        alert.team_id.write({'quality_mrb_category_id': category.id})
        alert.with_user(coordinator).write({'approval_user_id': board.id})
        alert.with_user(master).action_send_for_board_approval()
        request = alert.quality_mrb_request_id
        # Fixture emulates the persisted .92 snapshot shape, never changes a live document.
        historical = dict(request.quality_mrb_snapshot)
        historical.pop('action_corrective')
        request.with_context(mrb_context(self.env)).write({'quality_mrb_snapshot': historical})
        self.assertEqual(alert._quality_mrb_snapshot(), historical)
        request.with_user(board).action_approve()
        request.with_user(other).action_approve()
        self.assertTrue(alert.is_approved)
        self.assertIn('Першопричина:', alert.production_current_decision_id.reason)

    def test_quarantine_ui_alert_fills_actual_lot_workcenter_and_product(self):
        production, check, _q, _s = self._fail_held_production()
        alert = self.env['quality.alert'].create({'check_id': check.id})
        self.assertEqual(alert.product_id, production.product_id)
        self.assertEqual(alert.lot_id, check.automatic_sample_lot_id)
        self.assertEqual(alert.team_id, check.team_id)
        if check.workorder_id:
            self.assertEqual(alert.workcenter_id, check.workorder_id.workcenter_id)
        self.assertEqual(alert.check_id, check)
        self.assertFalse(alert.picking_id, 'Manufacturing must not invent a supplier receipt')
        self.assertEqual(check.quality_state, 'fail')

    def test_quarantine_ui_source_defaults_do_not_overwrite_chosen_or_conflicting_sources(self):
        production, check, _q, _s = self._fail_held_production()
        alerts = self.env['quality.alert']
        other = production.product_id.copy({'name': 'Unrelated UI93 product'})
        values = {'product_id': other.id}
        self.assertEqual(alerts._quality_complete_production_source(dict(values), {}, check), values)
        values = {'product_tmpl_id': other.product_tmpl_id.id}
        self.assertEqual(alerts._quality_complete_production_source(dict(values), {}, check), values)
        alternate = self.env['stock.lot'].create({'name': 'Explicit UI93 lot',
            'product_id': production.product_id.id, 'company_id': production.company_id.id})
        values = alerts._quality_complete_production_source({'lot_id': alternate.id}, {}, check)
        self.assertEqual(values['lot_id'], alternate.id)

    def test_quarantine_ui_both_native_buttons_open_legacy_alert_without_stock_changes(self):
        production, check, quarantine, _stock = self._fail_held_production()
        alert = self.env['quality.alert'].create({'check_id': check.id})
        original = (production.move_finished_ids, check.quality_state, alert.write_date)
        quantity = self.env['stock.quant']._get_available_quantity(production.product_id, quarantine, lot_id=alert.lot_id)
        for button in (production.button_scrap, production.button_unbuild):
            action = button()
            self.assertEqual((action['res_model'], action['res_id']), ('quality.alert', alert.id))
        self.assertEqual((production.move_finished_ids, check.quality_state, alert.write_date), original)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, quarantine, lot_id=alert.lot_id), quantity)

    def test_quarantine_ui_both_buttons_open_current_C_case_without_execution(self):
        production, check, _q, _s, alert, _coordinator, _master, _executor = self._stage_c_ordinary()
        decisions, operations = alert.production_decision_ids, alert.production_residual_operation_ids
        for button in (production.button_scrap, production.button_unbuild):
            action = button()
            self.assertEqual((action['res_model'], action['res_id']), ('quality.alert', alert.id))
        self.assertEqual((alert.production_decision_ids, alert.production_residual_operation_ids), (decisions, operations))
        self.assertEqual(check.quality_state, 'fail')

    def test_quarantine_ui_pending_without_alert_opens_checks_and_creates_no_alert(self):
        production, check, _q, _s = self._create_quarantine_order()
        production.button_mark_done()
        before = self.env['quality.alert'].search_count([])
        for button in (production.button_scrap, production.button_unbuild):
            self.assertEqual(button()['res_model'], 'quality.check')
        self.assertEqual(self.env['quality.alert'].search_count([]), before)
        self.assertEqual(check.quality_state, 'none')

    def test_quarantine_ui_native_buttons_outside_quarantine_are_preserved(self):
        production, check, _q, _s = self._create_quarantine_order()
        production.button_mark_done()
        self._pass_quarantine_check(check)
        self.assertEqual(production.button_scrap()['res_model'], 'stock.scrap')
        self.assertEqual(production.button_unbuild()['res_model'], 'mrp.unbuild')

    def test_unit_full_pass_native_picking_has_details_and_all_physical_IDs(self):
        production, units, quarantine, stock = self._unit_released_order(quantity=5)
        moves = production.quality_disposition_ids.release_move_ids
        self.assertEqual(moves.state, 'done')
        self.assertTrue(moves.picking_id)
        self.assertEqual(moves.picking_id.move_line_ids, moves.move_line_ids)
        self.assertEqual(moves.picking_id.move_line_ids.quality_unit_ids, units)
        self.assertEqual(moves.picking_id.move_line_ids.lot_id, units.lot_id)
        self.assertEqual(sum(moves.picking_id.move_line_ids.mapped('quantity')), 5)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=units.lot_id), 5)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, quarantine, lot_id=units.lot_id), 0)

    def test_unit_duplicate_does_not_authorize_explicit_quarantine_commands(self):
        production, units, quarantine, stock = self._unit_released_order(failed=(4, 5))
        production.location_dest_id = stock
        finished = production.move_finished_ids.copy_data()[0]
        finished['location_dest_id'] = quarantine.id
        with self.assertRaises(UserError), self.cr.savepoint():
            production.with_context({}, allowed_company_ids=production.company_id.ids).copy({
                'move_finished_ids': [Command.create(finished)]})
        with self.assertRaises(UserError), self.cr.savepoint():
            production.with_context({}, allowed_company_ids=production.company_id.ids).copy({
                'location_dest_id': quarantine.id})
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=units.lot_id), 3)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, quarantine, lot_id=units.lot_id), 2)

    def test_unit_native_duplicate_done_mo_starts_without_quarantine_or_history(self):
        production, units, quarantine, stock = self._unit_released_order(failed=(4, 5))
        disposition = production.quality_disposition_ids
        checks = production.quality_quarantine_check_ids
        sources = production.move_finished_ids
        cursors = units.mapped('current_line_id')
        # The original MO keeps its normal destination; only its posted
        # finished moves have been routed through quarantine.
        production.location_dest_id = stock
        duplicate = production.with_context({}, allowed_company_ids=production.company_id.ids).copy()
        self.assertEqual(duplicate.state, 'draft')
        self.assertTrue(duplicate.quality_partial_release_enabled)
        self.assertFalse(duplicate.quality_disposition_ids)
        self.assertFalse(duplicate.quality_unit_ids)
        self.assertFalse(duplicate.lot_producing_id)
        self.assertFalse(duplicate.move_finished_ids.move_line_ids)
        self.assertEqual(duplicate.move_finished_ids.location_dest_id, stock)
        self.assertEqual(production.quality_disposition_ids, disposition)
        self.assertEqual(production.quality_quarantine_check_ids, checks)
        self.assertEqual(production.move_finished_ids, sources)
        self.assertEqual(units.mapped('current_line_id'), cursors)
        self.assertEqual(checks.quality_state, 'fail')
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=units.lot_id), 3)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, quarantine, lot_id=units.lot_id), 2)

    def test_unit_disassembly_stock_failure_rolls_back_even_when_internal_caller_catches_error(self):
        _p, _q, children, _parents, source, _wh, _s, case, _m, executor = self._unit_disassembly_authorized()
        document = self._unit_managed_disassembly(case, source, children[3:], executor)
        move_class = type(self.env['stock.move'])
        native_done = move_class._action_done
        def fail_after_move(moves, *args, **kwargs):
            native_done(moves, *args, **kwargs)
            raise UserError('Test native hook failure after actual Stock posting')
        with patch.object(move_class, '_action_done', fail_after_move):
            caught = False
            try:
                document.action_validate()
            except UserError:
                caught = True
            self.assertTrue(caught)
        self.assertFalse(document.produce_line_ids)
        self.assertEqual(document.state, 'draft')
        self.assertEqual(children[3:].mapped('state'), ['active', 'active'])

        _p, _q, _children, parents, document, checks, warehouse, _stock, _case, _inspector, executor = self._unit_disassembly_sort_fixture()
        self._unit_scan(checks, parents[3:], failed=parents[4:].ids)
        checks.do_fail()
        picking_class = type(self.env['stock.picking'])
        native_picking_done = picking_class._action_done
        def fail_after_sort(pickings, *args, **kwargs):
            native_picking_done(pickings, *args, **kwargs)
            raise UserError('Test native picking hook failure after actual posting')
        with patch.object(picking_class, '_action_done', fail_after_sort):
            caught = False
            try:
                document.with_user(executor).action_sort_disassembly_components()
            except UserError:
                caught = True
            self.assertTrue(caught)
        self.assertFalse(document.quality_sort_picking_id)
        self.assertEqual(parents[3:].current_line_id.location_dest_id, warehouse.quality_disassembly_inspection_location_id)
        document.with_user(executor).action_sort_disassembly_components()
        scrap_class = type(self.env['stock.scrap'])
        native_scrap = scrap_class.do_scrap
        def fail_after_scrap(scraps, *args, **kwargs):
            native_scrap(scraps, *args, **kwargs)
            raise UserError('Test native scrap hook failure after actual posting')
        with patch.object(scrap_class, 'do_scrap', fail_after_scrap):
            caught = False
            try:
                document.with_user(executor).action_scrap_disassembly_components()
            except UserError:
                caught = True
            self.assertTrue(caught)
        self.assertFalse(document.quality_component_scrap_ids)
        self.assertEqual(parents[4].state, 'active')
        self.assertEqual(parents[4].current_line_id.location_dest_id, warehouse.quality_disassembly_defect_location_id)
        document.with_user(executor).action_scrap_disassembly_components()
        self.assertEqual(parents[4].state, 'scrapped')

    def test_unit_disassembly_final_scrap_only_failed_component_and_repeat_is_idempotent(self):
        production, original, children, parents, document, checks, warehouse, stock, case, _inspector, executor = self._unit_disassembly_sort_fixture()
        self._unit_scan(checks, parents[3:], failed=parents[4:].ids)
        checks.do_fail()
        document.with_user(executor).action_sort_disassembly_components()
        self.assertEqual(case.production_case_status, 'waiting_d')
        document.with_user(executor).action_scrap_disassembly_components()
        scraps = document.quality_component_scrap_ids
        self.assertEqual(len(scraps), 1)
        self.assertEqual(scraps.state, 'done')
        self.assertEqual(scraps.quality_d_unit_id, parents[4:])
        self.assertFalse(scraps.should_replenish)
        self.assertFalse(scraps.production_id)
        self.assertFalse(scraps.move_ids & production.move_raw_ids)
        self.assertEqual(sum(production.move_raw_ids.move_line_ids.mapped('quantity_product_uom')), 5)
        self.assertEqual(parents[4].state, 'scrapped')
        self.assertEqual(parents[3].state, 'active')
        self.assertEqual(parents[3].current_line_id.location_dest_id, stock)
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        self.assertEqual(children[3:].mapped('state'), ['unbuilt', 'unbuilt'])
        self.assertEqual(original.quality_state, 'fail')
        self.assertEqual(case.production_case_status, 'done')
        self.assertEqual(checks.do_alert()['res_id'], case.id)
        self.assertEqual(scraps.move_ids.move_line_ids.location_id, warehouse.quality_disassembly_defect_location_id)
        self.assertEqual(scraps.move_ids.move_line_ids.quantity, 1)
        document.with_user(executor).action_scrap_disassembly_components()
        self.assertEqual(document.quality_component_scrap_ids, scraps)
        self.assertEqual(sum(self.env['stock.quant'].search([
            ('product_id', '=', production.product_id.id), ('lot_id', '=', children.lot_id.id),
            ('location_id', '=', stock.id)]).mapped('quantity')), 3)

    def test_unit_disassembly_final_scrap_public_rpc_and_substitution_are_rejected(self):
        _p, _original, _children, parents, document, checks, _warehouse, _stock, _case, inspector, executor = self._unit_disassembly_sort_fixture()
        with self.assertRaises(UserError):
            document.with_user(executor).action_scrap_disassembly_components()
        self._unit_scan(checks, parents[3:], failed=parents[3:].ids)
        checks.do_fail()
        document.with_user(executor).action_sort_disassembly_components()
        with self.assertRaises(AccessError):
            document.with_user(inspector).action_scrap_disassembly_components()
        for values in ({'quality_d_unbuild_id': document.id}, {'quality_d_unit_id': parents[3].id}):
            with self.subTest(values=values), self.assertRaises(AccessError):
                self.env['stock.scrap'].with_user(executor).create(values)
        with self.assertRaises(AccessError):
            self.env['stock.scrap'].with_user(executor).with_context(default_quality_d_unbuild_id=document.id).create({})
        document.with_user(executor).action_scrap_disassembly_components()
        self.assertEqual(len(document.quality_component_scrap_ids), 2)
        for scrap in document.quality_component_scrap_ids.with_user(executor):
            for method in ('action_validate', 'do_scrap'):
                with self.subTest(method=method), self.assertRaises(AccessError):
                    getattr(scrap, method)()
            with self.assertRaises(AccessError):
                scrap.write({'quality_d_unbuild_id': False})
            with self.assertRaises(UserError):
                scrap.do_replenish()
        self.assertEqual(parents[3:].mapped('state'), ['scrapped', 'scrapped'])

    def test_unit_disassembly_multiple_consumed_lots_recover_exact_child_composition(self):
        first_mo, first, _q, _s = self._unit_released_order(quantity=1, lot_name='D-actual-A')
        _second_mo, second, _q, _s = self._unit_released_order(quantity=4, previous_production=first_mo, lot_name='D-actual-B')
        parents = first | second
        production, check, quarantine, stock = self._unit_order(input_units=parents, quantity=5)
        check.action_prepare_unit_labels()
        children = production.quality_unit_ids.sorted('suffix')
        actual = second[:3] | first | second[3:]
        for child, parent in zip(children, actual):
            child.bind_consumed_parent(parent.code)
        self._unit_scan(check, children, failed=children[3:].ids)
        check.do_fail()
        source = production.move_finished_ids.filtered(lambda move: move.product_id == production.product_id).move_line_ids
        fixture = production, check, children, parents, source, quarantine, stock
        _p, _q, _c, _r, _src, warehouse, _st, case, _master, executor = self._unit_disassembly_authorized(fixture)
        for child, parent in zip(children[3:], (first, second[3:])):
            document = self._unit_managed_disassembly(case, source, child, executor)
            document.action_validate()
            recovered = document.produce_line_ids.filtered(lambda move: move.product_id == parents.product_id).move_line_ids
            self.assertEqual(recovered.quality_unit_ids, parent)
            self.assertEqual(recovered.lot_id, parent.lot_id)
            self.assertEqual(recovered.quantity_product_uom, 1)
            self.assertEqual(recovered.location_dest_id, warehouse.quality_disassembly_inspection_location_id)
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        self.assertEqual(check.quality_state, 'fail')

    def test_unit_disassembly_sort_public_qc_move_and_scope_injection_are_rejected(self):
        _p, _q, _c, parents, document, checks, _wh, _s, _case, inspector, executor = self._unit_disassembly_sort_fixture()
        before = self.env['stock.move'].search_count([])
        for values in ({'quality_d_unbuild_id': document.id}, {'quality_d_unit_ids': [Command.set(parents[:1].ids)]}):
            with self.subTest(values=values), self.assertRaises(AccessError):
                self.env['quality.check'].with_user(inspector).create(values)
        with self.assertRaises(AccessError):
            self.env['quality.check'].with_user(inspector).with_context(default_quality_d_unbuild_id=document.id).create({})
        with self.assertRaises(AccessError):
            self.env['stock.move'].with_user(executor).with_context(default_quality_disassembly_sort_id=document.id).create({})
        with self.assertRaises(AccessError):
            document.with_user(executor).write({'quality_sort_scope': {}})
        with self.assertRaises(AccessError):
            checks.with_user(inspector).write({'quality_d_unit_ids': [Command.set(parents[:1].ids)]})
        self.assertEqual(self.env['stock.move'].search_count([]), before)

    def _unit_disassembly_sort_fixture(self, *, second_point=False):
        production, original, children, parents, source, warehouse, stock, case, _master, executor = self._unit_disassembly_authorized()
        document = self._unit_managed_disassembly(case, source, children[3:], executor)
        document.action_validate()
        inspector = self._stage_c_user('D-sort-inspector-%s' % production.id,
            ['quality.group_quality_manager', 'mrp.group_mrp_user'])
        for number in range(2 if second_point else 1):
            self.env['quality.point'].create({'title': 'D exact component inspection %s' % number,
                'company_id': production.company_id.id, 'team_id': original.team_id.id,
                'test_type_id': original.point_id.test_type_id.id, 'x_control_stage': 'in_process',
                'visual_sample_control_required': True, 'product_ids': [Command.set(parents.product_id.ids)],
                'picking_type_ids': [Command.set(warehouse.int_type_id.ids)], 'operation_id': False})
        document.with_user(inspector).write({'quality_sort_inspector_id': inspector.id})
        document.with_user(inspector).action_prepare_disassembly_component_checks()
        checks = document.sudo().quality_sort_check_ids.with_user(inspector)
        for check in checks:
            check.get_measurement_matrix_data()
        return production, original, children, parents, document, checks, warehouse, stock, case, inspector, executor

    def test_unit_disassembly_sort_mixed_preserves_good_finished_and_component_identity(self):
        production, original, children, parents, document, checks, warehouse, stock, _case, _inspector, executor = self._unit_disassembly_sort_fixture(second_point=True)
        for check in checks:
            self._unit_scan(check, parents[3:], failed=parents[4:].ids if check == checks[-1] else [])
            check.do_fail() if check == checks[-1] else check.do_pass()
        before = len(production._quality_matrix_checks())
        result = document.with_user(executor).action_sort_disassembly_components()
        picking = document.quality_sort_picking_id
        self.assertEqual(result['res_id'], picking.id)
        self.assertEqual(picking.state, 'done')
        self.assertEqual(parents[3].current_line_id.location_dest_id, stock)
        self.assertEqual(parents[4].current_line_id.location_dest_id, warehouse.quality_disassembly_defect_location_id)
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        self.assertEqual(children[3:].mapped('state'), ['unbuilt', 'unbuilt'])
        self.assertEqual(original.quality_state, 'fail')
        self.assertEqual(len(production._quality_matrix_checks()), before)
        self.assertEqual(document.with_user(executor).action_sort_disassembly_components()['res_id'], picking.id)
        self.assertEqual(len(picking.move_line_ids), 2)
        subsequent, next_check, _q, _stock = self._unit_order(input_units=parents[3:4], quantity=1)
        self.assertEqual(subsequent.move_raw_ids.move_line_ids.quality_unit_ids, parents[3:4])
        self.assertEqual(parents[3].state, 'active')
        unavailable = self.env['stock.move'].create({'name': 'Rejected defective recovered component',
            'product_id': parents.product_id.id, 'product_uom': parents.product_id.uom_id.id,
            'product_uom_qty': 1, 'company_id': production.company_id.id,
            'location_id': stock.id, 'location_dest_id': subsequent.production_location_id.id})
        unavailable._action_confirm()
        with self.assertRaises(UserError):
            unavailable.with_user(executor).select_physical_unit(parents[4].code)

    def test_unit_disassembly_sort_pending_required_point_blocks_all_components(self):
        _p, original, _children, parents, document, checks, warehouse, _stock, _case, _i, executor = self._unit_disassembly_sort_fixture(second_point=True)
        self._unit_scan(checks[0], parents[3:])
        checks[0].do_pass()
        with self.assertRaises(UserError):
            document.with_user(executor).action_sort_disassembly_components()
        self.assertFalse(document.quality_sort_picking_id)
        self.assertEqual(parents[3:].current_line_id.location_dest_id, warehouse.quality_disassembly_inspection_location_id)
        self.assertEqual(original.quality_state, 'fail')

    def test_unit_disassembly_sort_global_fail_without_failed_identity_holds_all(self):
        _p, _q, _children, parents, document, checks, warehouse, _stock, _case, _i, executor = self._unit_disassembly_sort_fixture()
        self._unit_scan(checks, parents[3:])
        checks.do_fail()
        with self.assertRaises(UserError):
            document.with_user(executor).action_sort_disassembly_components()
        self.assertFalse(document.quality_sort_picking_id)
        self.assertEqual(parents[3:].current_line_id.location_dest_id, warehouse.quality_disassembly_inspection_location_id)

    def test_unit_disassembly_sort_all_pass_and_all_fail_use_exact_component_destinations(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                _p, original, children, parents, document, checks, warehouse, stock, _case, _i, executor = self._unit_disassembly_sort_fixture()
                for check in checks:
                    self._unit_scan(check, parents[3:], failed=parents[3:].ids if failed else [])
                    check.do_fail() if failed else check.do_pass()
                document.with_user(executor).action_sort_disassembly_components()
                self.assertEqual(parents[3:].current_line_id.location_dest_id,
                    warehouse.quality_disassembly_defect_location_id if failed else stock)
                self.assertEqual(original.quality_state, 'fail')
                self.assertEqual(children[:3].current_line_id.location_dest_id, stock)

    def test_unit_disassembly_sort_inspector_has_no_execution_authority_and_results_stay_frozen(self):
        _p, _q, _children, parents, document, checks, _wh, _stock, _case, inspector, executor = self._unit_disassembly_sort_fixture()
        with self.assertRaises(AccessError):
            document.with_user(executor).write({'quality_sort_inspector_id': executor.id})
        for check in checks:
            with self.assertRaises(AccessError):
                check.with_user(executor).bind_production_unit(parents[3].code, quick_pass=True)
            self._unit_scan(check, parents[3:])
            check.do_pass()
            with self.assertRaises(UserError):
                check.write({'quality_state': 'fail'})
            with self.assertRaises(UserError):
                check.write({'user_id': executor.id})
        with self.assertRaises(AccessError):
            document.with_user(inspector).action_sort_disassembly_components()
        document.with_user(executor).action_sort_disassembly_components()
        with self.assertRaises(AccessError):
            checks[0].bind_production_unit(parents[3].code, quick_pass=True)
        with self.assertRaises(AccessError):
            document.write({'quality_sort_picking_id': False})

    def _unit_disassembly_authorized(self, fixture=None):
        production, check, children, parents, source, _inspection, stock = fixture or self._unit_disassembly_fixture()
        case = check.quality_assignment_alert_id or production.quality_production_case_ids
        coordinator = self._stage_c_user('D-coordinator-%s' % production.id,
            ['quality.group_quality_manager', 'stock.group_stock_manager', 'mrp.group_mrp_user'])
        master = self._stage_c_user('D-master-%s' % production.id, ['quality_vataga.group_quality_production_master'])
        executor = self._stage_c_user('D-executor-%s' % production.id,
            ['quality_vataga.group_quality_production_executor', 'stock.group_stock_user', 'mrp.group_mrp_user'])
        case.with_user(coordinator).write({'production_master_id': master.id, 'production_executor_id': executor.id,
                    'production_assignment_reason': 'Explicit separate D test actors'})
        case.with_user(master).write({'decision_type': 'unbuild', 'decision_reason': 'Recover confirmed bad pieces only',
                                     'reason_id': self._stage_c_root_cause().id})
        case.with_user(master).action_confirm_ordinary_production()
        case.with_user(executor).action_execute_ordinary_production()
        warehouse = production.picking_type_id.warehouse_id
        warehouse.with_user(coordinator).action_configure_quality_disassembly()
        return production, check, children, parents, source, warehouse, stock, case, master, executor

    def _unit_disassembly_collective(self):
        production, check, children, parents, source, _inspection, stock = self._unit_disassembly_fixture()
        case = production.quality_production_case_ids
        coordinator = self._stage_c_user('D-MRB-manager-%s' % production.id,
            ['quality.group_quality_manager', 'stock.group_stock_manager', 'mrp.group_mrp_user'])
        master = self._stage_c_user('D-MRB-master-%s' % production.id, ['quality_vataga.group_quality_production_master'])
        first = self._stage_c_user('D-MRB-executor-%s' % production.id,
            ['quality_vataga.group_quality_board_approval', 'stock.group_stock_user', 'mrp.group_mrp_user'])
        second = self._stage_c_user('D-MRB-voter-%s' % production.id, ['quality_vataga.group_quality_board_approval'])
        category = self.env['approval.category'].create({'name': 'D actual unanimous decision',
            'company_id': production.company_id.id, 'approval_minimum': 2,
            'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True}) for user in first | second]})
        team = self.env['quality.alert.team'].create({'name': 'D MRB isolated test', 'quality_mrb_category_id': category.id})
        case.with_user(coordinator).write({'team_id': team.id, 'production_master_id': master.id,
            'approval_user_id': first.id, 'production_assignment_reason': 'Explicit critical D actor'})
        case.with_user(master).write({'decision_type': 'unbuild', 'decision_reason': 'Critical D: physical recovery',
                                     'reason_id': self._stage_c_root_cause().id})
        case.with_user(master).action_send_for_board_approval()
        request = case.quality_mrb_request_id
        request.with_user(first).action_approve()
        self.assertFalse(case.is_approved)
        with self.assertRaises(UserError):
            case.with_user(first).action_execute_board_quarantine()
        request.with_user(second).action_approve()
        case.with_user(first).action_execute_board_quarantine()
        production.picking_type_id.warehouse_id.with_user(coordinator).action_configure_quality_disassembly()
        return production, check, children, parents, source, stock, case, first, second, request

    def _unit_managed_disassembly(self, case, source, selected, executor):
        return self.env['mrp.unbuild'].with_user(executor).create({
            'quality_alert_id': case.id, 'lot_id': source.lot_id.id,
            'product_qty': len(selected), 'quality_unit_ids': [Command.set(selected.ids)]})

    def test_unit_disassembly_public_ordinary_two_users_preserves_good_and_repeat(self):
        production, check, children, parents, source, warehouse, stock, case, _master, executor = self._unit_disassembly_authorized()
        document = self._unit_managed_disassembly(case, source, children[3:], executor)
        self.assertEqual(document.state, 'draft')
        self.assertFalse(document.produce_line_ids)
        self.assertTrue(document.action_validate())
        moves = document.produce_line_ids
        self.assertTrue(document.action_unbuild())
        self.assertEqual(document.produce_line_ids, moves)
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        self.assertEqual(children[3:].mapped('state'), ['unbuilt', 'unbuilt'])
        self.assertEqual(parents[3:].current_line_id.location_dest_id, warehouse.quality_disassembly_inspection_location_id)
        self.assertEqual(check.quality_state, 'fail')
        self.assertEqual(document.quality_disposition_id, production.quality_disposition_ids)
        self.assertEqual(production.quality_disposition_ids.remaining_qty, 0)
        self.assertEqual(case.production_case_held_qty, 0)
        self.assertEqual(case.production_case_disassembled_qty, 2)
        self.assertEqual(case.production_case_status, 'waiting_d')

    def test_unit_disassembly_public_two_partial_orders_keep_exact_parent_partition(self):
        _production, check, children, parents, source, warehouse, stock, case, _master, executor = self._unit_disassembly_authorized()
        first = self._unit_managed_disassembly(case, source, children[3:4], executor)
        first.action_unbuild()
        self.assertEqual(children[4].state, 'active')
        self.assertEqual(case.production_case_held_qty, 1)
        self.assertEqual(case.production_case_disassembled_qty, 1)
        second = self._unit_managed_disassembly(case, source, children[4:], executor)
        second.action_validate()
        self.assertEqual(first.state, 'done')
        self.assertEqual(second.state, 'done')
        self.assertEqual(parents[3:].current_line_id.location_dest_id, warehouse.quality_disassembly_inspection_location_id)
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        self.assertEqual(check.quality_state, 'fail')

    def test_unit_disassembly_public_pending_document_occupies_its_bad_ids(self):
        _p, _q, children, _parents, source, _wh, _s, case, _master, executor = self._unit_disassembly_authorized()
        document = self._unit_managed_disassembly(case, source, children[3:4], executor)
        with self.assertRaises(UserError):
            self._unit_managed_disassembly(case, source, children[3:4], executor)
        other = self._unit_managed_disassembly(case, source, children[4:], executor)
        self.assertFalse((document | other).produce_line_ids)
        self.assertFalse(case.with_user(executor).quality_disassembly_can_prepare)
        self.assertEqual(document.quality_allowed_unit_ids, children[3:4])
        self.assertEqual(other.quality_allowed_unit_ids, children[4:])

    def test_unit_disassembly_public_master_cannot_prepare_or_execute_own_decision(self):
        _p, _q, children, _parents, source, _wh, _s, case, master, executor = self._unit_disassembly_authorized()
        with self.assertRaises(AccessError):
            self._unit_managed_disassembly(case, source, children[3:], master)
        document = self._unit_managed_disassembly(case, source, children[3:], executor)
        with self.assertRaises(AccessError):
            document.with_user(master).action_validate()
        self.assertFalse(document.produce_line_ids)

    def test_unit_disassembly_public_both_roles_do_not_make_master_the_assigned_executor(self):
        _p, _q, children, _parents, source, _wh, _s, case, master, executor = self._unit_disassembly_authorized()
        master.groups_id = [Command.link(self.env.ref(name).id) for name in [
            'quality_vataga.group_quality_production_executor', 'stock.group_stock_user', 'mrp.group_mrp_user']]
        document = self._unit_managed_disassembly(case, source, children[3:4], executor)
        with self.assertRaises(AccessError):
            document.with_user(master).action_unbuild()
        self.assertFalse(document.produce_line_ids)

    def test_unit_disassembly_public_cancel_keeps_history_and_releases_only_unposted_claim(self):
        _p, _q, children, _parents, source, _wh, _s, case, _master, executor = self._unit_disassembly_authorized()
        document = self._unit_managed_disassembly(case, source, children[3:4], executor)
        with self.assertRaises(UserError):
            document.action_cancel_quality_disassembly()
        document.quality_cancel_reason = 'Test: physical selection withdrawn before operation'
        document.action_cancel_quality_disassembly()
        self.assertEqual(document.state, 'cancelled')
        replacement = self._unit_managed_disassembly(case, source, children[3:4], executor)
        with self.assertRaises(UserError):
            document.unlink()
        self.assertFalse(replacement.produce_line_ids)
        with self.assertRaises(UserError):
            document.action_validate()

    def test_unit_disassembly_public_substitution_and_derived_metadata_rejected(self):
        production, _q, children, _parents, source, _wh, stock, case, _master, executor = self._unit_disassembly_authorized()
        document = self._unit_managed_disassembly(case, source, children[3:4], executor)
        for expected, values in [(AccessError, {'state': 'done'}), (AccessError, {'quality_source_line_ids': [Command.clear()]}),
                       (AccessError, {'quality_disassembly_snapshot': {}}), (UserError, {'quality_alert_id': False}),
                       (UserError, {'location_id': stock.id}), (UserError, {'mo_id': False})]:
            with self.subTest(values=values), self.assertRaises(expected):
                document.write(values)
        with self.assertRaises(UserError):
            document.write({'quality_unit_ids': [Command.set(children[:1].ids)]})
        self.assertEqual(document.mo_id, production)
        self.assertFalse(document.produce_line_ids)

    def test_unit_disassembly_public_create_cannot_carry_nested_stock_commands_into_private_context(self):
        production, _q, children, _parents, source, _wh, stock, case, _master, executor = self._unit_disassembly_authorized()
        scrap_location = self.env['stock.scrap'].new({
            'product_id': production.product_id.id, 'company_id': production.company_id.id}).scrap_location_id
        attack = {'quality_alert_id': case.id, 'lot_id': source.lot_id.id, 'product_qty': 1,
            'quality_unit_ids': [Command.set(children[3:4].ids)],
            'produce_line_ids': [Command.create({'name': 'Rejected nested removal of previously good item',
                'product_id': production.product_id.id, 'product_uom': production.product_uom_id.id,
                'product_uom_qty': 1, 'quantity': 1, 'state': 'done', 'location_id': stock.id,
                'location_dest_id': scrap_location.id, 'move_line_ids': [Command.create({
                    'product_id': production.product_id.id, 'product_uom_id': production.product_uom_id.id,
                    'lot_id': source.lot_id.id, 'location_id': stock.id, 'location_dest_id': scrap_location.id,
                    'quantity': 1, 'picked': True, 'quality_unit_ids': [Command.set(children[:1].ids)]})]})]}
        before = self.env['stock.move'].search_count([])
        with self.assertRaises(AccessError):
            self.env['mrp.unbuild'].with_user(executor).create(attack)
        self.assertEqual(self.env['stock.move'].search_count([]), before)
        self.assertEqual(sum(self.env['stock.quant'].search([
            ('product_id', '=', production.product_id.id), ('lot_id', '=', source.lot_id.id),
            ('location_id', '=', stock.id)]).mapped('quantity')), 3)

    def test_unit_disassembly_collective_requires_all_votes_and_same_board_executor(self):
        _production, check, children, parents, source, stock, case, first, second, request = self._unit_disassembly_collective()
        document = self._unit_managed_disassembly(case, source, children[3:], first)
        with self.assertRaises(AccessError):
            document.with_user(second).action_validate()
        document.action_validate()
        self.assertEqual(document.state, 'done')
        self.assertTrue(all(row.status == 'approved' for row in request.approver_ids))
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        self.assertTrue(parents[3:].current_line_id.location_dest_id.quality_quarantine)
        self.assertEqual(check.quality_state, 'fail')

    def test_unit_disassembly_public_defaults_and_write_cannot_inject_stock_or_evidence(self):
        production, _q, children, _parents, source, _wh, stock, case, _master, executor = self._unit_disassembly_authorized()
        values = {'quality_alert_id': case.id, 'lot_id': source.lot_id.id, 'product_qty': 1,
                  'quality_unit_ids': [Command.set(children[3:4].ids)]}
        before = self.env['stock.move'].search_count([])
        for name, value in [('produce_line_ids', [Command.create({'name': 'Rejected default command'})]),
                            ('consume_line_ids', [Command.create({'name': 'Rejected consume default'})]),
                            ('quality_disassembly_snapshot', {'decision_id': -1}),
                            ('quality_recovery_plan', {'finished_unit_ids': children[:1].ids}),
                            ('quality_source_line_ids', [Command.set(source.ids)]), ('state', 'done')]:
            with self.subTest(field=name), self.assertRaises(AccessError):
                self.env['mrp.unbuild'].with_user(executor).with_context(**{'default_' + name: value}).create(values)
        document = self.env['mrp.unbuild'].with_user(executor).with_context(
            default_message_partner_ids=[Command.create({'name': 'Rejected unrelated nested partner'})],
            default_location_dest_id=stock.id).create(values)
        self.assertFalse(document.message_partner_ids.filtered(lambda partner: partner.name == 'Rejected unrelated nested partner'))
        self.assertNotEqual(document.location_dest_id, stock)
        for field in ('produce_line_ids', 'consume_line_ids', 'message_partner_ids'):
            with self.subTest(write=field), self.assertRaises(AccessError):
                document.write({field: [Command.create({'name': 'Rejected nested write'})]})
        self.assertEqual(document.state, 'draft')
        self.assertFalse(document.produce_line_ids | document.consume_line_ids)
        self.assertEqual(self.env['stock.move'].search_count([]), before)
        self.assertEqual(sum(self.env['stock.quant'].search([
            ('product_id', '=', production.product_id.id), ('lot_id', '=', source.lot_id.id),
            ('location_id', '=', stock.id)]).mapped('quantity')), 3)

    def test_unit_disassembly_collective_current_policy_loss_blocks_remaining_piece(self):
        _p, _q, children, _parents, source, _stock, case, first, second, request = self._unit_disassembly_collective()
        initial = self._unit_managed_disassembly(case, source, children[3:4], first)
        initial.action_validate()
        remaining = self._unit_managed_disassembly(case, source, children[4:], first)
        second.active = False
        with self.assertRaises(UserError):
            remaining.action_unbuild()
        self.assertEqual(remaining.state, 'draft')
        self.assertFalse(remaining.produce_line_ids)
        self.assertTrue(all(row.status == 'approved' for row in request.approver_ids))

    def test_unit_disassembly_standard_serial_component_and_finished_identity_preserved(self):
        _origin, parents, _q, _s = self._unit_released_order(quantity=1, tracking='serial')
        production, check, quarantine, stock = self._unit_order(input_units=parents, quantity=1, tracking='serial')
        check.action_prepare_unit_labels()
        children = production.quality_unit_ids
        children.bind_consumed_parent(parents.code)
        self._unit_scan(check, children, failed=children.ids)
        check.do_fail()
        source = production.move_finished_ids.filtered(lambda move: move.product_id == production.product_id).move_line_ids
        fixture = production, check, children, parents, source, quarantine, stock
        _p, _q, _c, _r, _src, warehouse, _st, case, _master, executor = self._unit_disassembly_authorized(fixture)
        document = self._unit_managed_disassembly(case, source, children, executor)
        document.action_validate()
        self.assertEqual(children.state, 'unbuilt')
        self.assertTrue(children.lot_id.exists())
        self.assertEqual(parents.state, 'active')
        self.assertEqual(parents.current_line_id.location_dest_id, warehouse.quality_disassembly_inspection_location_id)
        self.assertEqual(parents.current_line_id.lot_id, parents.lot_id)
        self.assertEqual(check.quality_state, 'fail')

    def test_unit_disassembly_after_assigned_inspection_multiple_source_lines_same_lot(self):
        production, original, children, parents, _source, inspection, stock = self._unit_disassembly_fixture(failed=False)
        root, _request = self._unit_assignment(production, children)
        self._unit_scan(root, children, failed=children[3:].ids)
        root.do_fail()
        source = root.quality_assignment_hold_id.move_line_ids.filtered(lambda line: line.quantity > 0)
        fixture = production, root, children, parents, source, inspection, stock
        _p, _q, _c, _r, _src, _wh, _st, case, _master, executor = self._unit_disassembly_authorized(fixture)
        document = self._unit_managed_disassembly(case, source, children[3:], executor)
        document.action_validate()
        self.assertEqual(document.state, 'done')
        self.assertEqual(original.quality_state, 'pass')
        self.assertEqual(root.quality_state, 'fail')
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        self.assertEqual(children[3:].mapped('state'), ['unbuilt', 'unbuilt'])

        self.assertEqual(set(document.quality_source_line_ids.ids), set(source.filtered(
            lambda line: line.quality_unit_ids & children[3:]).ids))
        self.assertEqual(document.produce_line_ids.filtered(lambda move: move.product_id == production.product_id).origin_returned_move_id,
                         production.move_finished_ids.filtered(lambda move: move.product_id == production.product_id))

    def _unit_disassembly_fixture(self, failed=True, *, legacy=True):
        from ..models.production_disassembly_stock import disassembly_context
        _origin, parents, _q, _s = self._unit_released_order(quantity=5)
        production, check, quarantine, stock = self._unit_order(input_units=parents, quantity=5)
        check.action_prepare_unit_labels()
        children = production.quality_unit_ids.sorted('suffix')
        for child, parent in zip(children, parents.sorted('suffix')):
            child.bind_consumed_parent(parent.code)
        self._unit_scan(check, children, failed=children[3:].ids if failed else [])
        check.do_fail() if failed else check.do_pass()
        self.assertEqual(production.quality_disposition_ids.released_qty, 3 if failed else 5)
        inspection = self.env['stock.location'].with_context(disassembly_context(self.env)).create({
            'name': 'Test D protected inspection', 'usage': 'internal', 'quality_quarantine': True,
            'location_id': production.picking_type_id.warehouse_id.view_location_id.id,
            'company_id': production.company_id.id})
        source = production.move_finished_ids.filtered(lambda move: move.product_id == production.product_id).move_line_ids
        if legacy:
            # These existing tests exercise pre-upgrade decisions. The new
            # direct-flow tests explicitly request legacy=False. Transactional
            # fixtures do not modify stored user acceptance documents.
            from ..models.production_residual_stock import case_context
            production.quality_production_case_ids.with_context(case_context(self.env)).write({'production_native_operations': False})
        return production, check, children, parents.sorted('suffix'), source, inspection, stock

    def _unit_disassembly_plan(self, production, children, selected, recovered=()):
        from ..models.production_disassembly_plan import plan_component_recovery
        lines = production.move_raw_ids.move_line_ids.filtered(lambda line: line.state == 'done' and line.quantity > 0)
        raw = [dict(id=line.id, production_id=production.id, company_id=line.company_id.id,
                    product_id=line.product_id.id, uom_id=line.product_id.uom_id.id,
                    quantity=line.quantity_product_uom, state=line.state, tracking=line.product_id.tracking,
                    lot_id=line.lot_id.id, unit_ids=line.quality_unit_ids.ids,
                    unit_quantity=self.env.ref('uom.product_uom_unit')._compute_quantity(
                        1, line.product_id.uom_id, round=False)) for line in lines]
        compositions = [dict(id=child.id, production_id=production.id, company_id=child.company_id.id,
            components=[dict(raw_line_id=line.id, quantity=self.env.ref('uom.product_uom_unit')._compute_quantity(
                len(child.parent_ids & line.quality_unit_ids), line.product_id.uom_id, round=False),
                unit_ids=(child.parent_ids & line.quality_unit_ids).ids)
                for line in lines if child.parent_ids & line.quality_unit_ids]) for child in children]
        return plan_component_recovery(raw, compositions, selected.ids, recovered)

    def _unit_disassembly_document(self, production, source, inspection, quantity):
        from ..models.production_disassembly_stock import disassembly_context
        return self.env['mrp.unbuild'].with_context(disassembly_context(self.env)).create({
            'product_id': production.product_id.id, 'product_qty': quantity,
            'product_uom_id': self.env.ref('uom.product_uom_unit').id, 'mo_id': production.id,
            'bom_id': production.bom_id.id, 'lot_id': source.lot_id.id,
            'location_id': source.location_dest_id.id, 'location_dest_id': inspection.id,
            'company_id': production.company_id.id})

    def test_unit_disassembly_capsule_preserves_good_three_and_recovers_only_bad_parents(self):
        from ..models.production_disassembly_stock import complete_exact_unbuild
        production, check, children, parents, source, inspection, stock = self._unit_disassembly_fixture()
        plan = self._unit_disassembly_plan(production, children, children[3:])
        document = self._unit_disassembly_document(production, source, inspection, 2)
        self.assertEqual(document.location_dest_id, inspection)
        self.assertEqual(document.location_id, source.location_dest_id)
        self.assertEqual(document.company_id, document.env.company)
        self.assertEqual(document.state, 'draft')
        self.assertFalse(document.produce_line_ids | document.consume_line_ids)
        self.assertEqual(document.location_dest_id.warehouse_id, stock.warehouse_id)
        complete_exact_unbuild(document, source, plan)
        self.assertEqual(document.state, 'done')
        self.assertEqual(children[:3].mapped('state'), ['active'] * 3)
        self.assertEqual(children[3:].mapped('state'), ['unbuilt'] * 2)
        self.assertEqual(children[:3].current_line_id.location_dest_id, stock)
        self.assertEqual(parents[3:].current_line_id.location_dest_id, inspection)
        self.assertEqual(parents[:3].current_line_id.location_dest_id, production.production_location_id)
        self.assertEqual(check.quality_state, 'fail')
        self.assertTrue(children[3:].terminal_line_id)
        self.assertTrue(source.lot_id.exists())
        self.assertEqual(sum(self.env['stock.quant'].search([
            ('product_id', '=', production.product_id.id), ('lot_id', '=', source.lot_id.id),
            ('location_id', '=', stock.id)]).mapped('quantity')), 3)

    def test_unit_disassembly_capsule_two_partial_documents_do_not_repeat_component(self):
        from ..models.production_disassembly_stock import complete_exact_unbuild
        production, check, children, parents, source, inspection, stock = self._unit_disassembly_fixture()
        previous = []
        documents = self.env['mrp.unbuild']
        for child in children[3:]:
            plan = self._unit_disassembly_plan(production, children, child, previous)
            document = self._unit_disassembly_document(production, source, inspection, 1)
            complete_exact_unbuild(document, source, plan)
            previous.append(plan)
            documents |= document
        self.assertEqual(documents.mapped('state'), ['done', 'done'])
        self.assertEqual(parents[3:].current_line_id.location_dest_id, inspection)
        self.assertEqual(sum(documents.produce_line_ids.filtered(
            lambda move: move.product_id == parents.product_id).mapped('quantity')), 2)
        self.assertEqual(check.quality_state, 'fail')

    def test_unit_disassembly_capsule_public_and_boolean_tokens_cannot_authorize(self):
        from ..models.production_disassembly_stock import DISASSEMBLY_CONTEXT, complete_exact_unbuild
        production, _check, children, _parents, source, inspection, _stock = self._unit_disassembly_fixture()
        plan = self._unit_disassembly_plan(production, children, children[3:])
        document = self._unit_disassembly_document(production, source, inspection, 2)
        for context in ({}, {DISASSEMBLY_CONTEXT: True, QUARANTINE_CONTEXT: True}):
            with self.subTest(context=context), self.assertRaises(AccessError):
                complete_exact_unbuild(document.with_context(context), source, plan)
        self.assertFalse(document.produce_line_ids)
        self.assertEqual(document.state, 'draft')

    def test_unit_disassembly_capsule_repeat_document_and_retired_identity_rejected(self):
        from ..models.production_disassembly_stock import complete_exact_unbuild
        production, _check, children, _parents, source, inspection, _stock = self._unit_disassembly_fixture()
        plan = self._unit_disassembly_plan(production, children, children[3:4])
        document = self._unit_disassembly_document(production, source, inspection, 1)
        complete_exact_unbuild(document, source, plan)
        with self.assertRaises(UserError):
            complete_exact_unbuild(document, source, plan)
        another = self._unit_disassembly_document(production, source, inspection, 1)
        with self.assertRaises(UserError):
            complete_exact_unbuild(another, source, plan)
        self.assertFalse(another.produce_line_ids)

    def test_unit_disassembly_capsule_rejects_parent_of_previously_released_child(self):
        from ..models.production_disassembly_stock import complete_exact_unbuild
        production, _check, children, _parents, source, inspection, _stock = self._unit_disassembly_fixture()
        plan = self._unit_disassembly_plan(production, children, children[:1])
        plan['finished_unit_ids'] = children[3:4].ids
        document = self._unit_disassembly_document(production, source, inspection, 1)
        with self.assertRaises(UserError):
            complete_exact_unbuild(document, source, plan)
        self.assertFalse(document.produce_line_ids)

    def test_unit_disassembly_capsule_requires_protected_inspection_destination(self):
        from ..models.production_disassembly_stock import complete_exact_unbuild
        production, _check, children, _parents, source, _inspection, stock = self._unit_disassembly_fixture()
        plan = self._unit_disassembly_plan(production, children, children[3:4])
        document = self._unit_disassembly_document(production, source, stock, 1)
        with self.assertRaises(UserError):
            complete_exact_unbuild(document, source, plan)
        self.assertFalse(document.produce_line_ids)

    def test_unit_disassembly_native_unbuild_links_cannot_bypass_C_guard(self):
        production, _check, _children, _parents, source, inspection, stock = self._unit_disassembly_fixture()
        document = self._unit_disassembly_document(production, source, inspection, 1)
        for field in ('unbuild_id', 'consume_unbuild_id'):
            with self.subTest(field=field), self.assertRaises(UserError):
                self.env['stock.move'].create({'name': 'Rejected alternate unbuild move',
                    'product_id': production.product_id.id, 'product_uom_qty': 1,
                    'product_uom': production.product_uom_id.id,
                    'location_id': stock.id, 'location_dest_id': production.production_location_id.id,
                    field: document.id})

    def _unit_assignment(self, production, units, *, hold=True, inspector=None):
        inspector = inspector or self._stage_c_user('assigned-inspector-%s-%s' % (
            production.id, self.env['quality.production.inspection.request'].search_count([])),
            ['quality.group_quality_manager', 'stock.group_stock_user', 'mrp.group_mrp_user'])
        request = self.env['quality.production.inspection.request'].create({
            'production_id': production.id, 'inspector_id': inspector.id,
            'reason': 'Explicit independent inspection of actual physical parts'})
        for unit in units:
            request.code = unit.code
            request.action_add_code()
        request.action_assign()
        root = request.assigned_check_id
        if hold:
            root.action_isolate_assigned_units()
            for check in root._assignment_checks().with_user(inspector).with_context(
                    allowed_company_ids=production.company_id.ids):
                check.get_measurement_matrix_data()
        return root.with_user(inspector).with_context(allowed_company_ids=production.company_id.ids), request

    def test_unit_assigned_request_checks_assignee_in_source_company_only(self):
        production, units, _quarantine, _stock = self._unit_released_order(quantity=1)
        other_company = self.env['res.company'].create({'name': 'Assigned inspection unrelated company'})
        allowed = (self.env.company | other_company).ids
        coordinator_production = production.with_context(allowed_company_ids=allowed)
        inspector = self._stage_c_user('assigned-company-%s' % production.id, ['quality.group_quality_user'])
        request = self.env['quality.production.inspection.request'].with_context(
            allowed_company_ids=allowed).create({'production_id': coordinator_production.id,
            'inspector_id': inspector.id, 'reason': 'Coordinator and inspector company sets differ'})
        request.code = units.code
        request.action_add_code()
        request.action_assign()
        root = request.assigned_check_id
        self.assertEqual(root.company_id, production.company_id)
        root.with_user(inspector).with_context(allowed_company_ids=production.company_id.ids).read(['name'])
        self.assertFalse(root.quality_assignment_hold_id)
        unauthorized = self._stage_c_user('assigned-no-company-%s' % production.id, ['quality.group_quality_user'])
        unauthorized.write({'company_ids': [Command.set(other_company.ids)], 'company_id': other_company.id})
        second = request.copy({'inspector_id': unauthorized.id, 'assigned_check_id': False})
        with self.assertRaises(UserError), self.cr.savepoint():
            second.action_assign()

    def test_unit_assigned_request_hold_pass_preserves_initial_release_and_identity(self):
        production, units, quarantine, stock = self._unit_released_order(quantity=3)
        original = production.quality_disposition_ids
        snapshot, source, release, codes = original.snapshot, units.source_line_id, units.release_line_id, units.mapped('code')
        moves = production.move_finished_ids
        root, request = self._unit_assignment(production, units[:2], hold=False)
        self.assertEqual(root.operation_product_quantity, 2)
        self.assertTrue(root.operation_product_quantity_label.startswith('2'))
        self.assertEqual(production._quality_matrix_checks().operation_product_quantity, 3)
        self.assertFalse(root.quality_assignment_hold_id)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=units.lot_id), 3)
        request.action_assign()
        self.assertEqual(request.assigned_check_id, root)
        root.action_isolate_assigned_units()
        picking = root.quality_assignment_hold_id
        root.action_isolate_assigned_units()
        self.assertEqual(root.quality_assignment_hold_id, picking)
        self.assertEqual(picking.move_ids.move_line_ids.quality_unit_ids, units[:2])
        self.assertEqual(picking.move_line_ids, picking.move_ids.move_line_ids)
        self.assertEqual(len(picking.move_ids.move_line_ids), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=units.lot_id), 1)
        root.action_scan_production_unit()
        self.assertEqual(root.automatic_sample_count, 2)
        self._unit_scan(root, units[:2].sorted('suffix', reverse=True))
        root.do_pass()
        result = root.quality_assignment_disposition_id
        self.assertFalse(result.production_id)
        self.assertEqual(result.inspection_check_id, root)
        self.assertEqual((result.released_qty, result.remaining_qty), (2, 0))
        self.assertEqual(result.release_move_ids.picking_id.move_line_ids, result.release_move_ids.move_line_ids)
        self.assertEqual(result.release_move_ids.picking_id.move_line_ids.quality_unit_ids, units[:2])
        self.assertEqual(production.quality_disposition_ids, original)
        self.assertEqual(original.snapshot, snapshot)
        self.assertEqual(production.move_finished_ids, moves)
        self.assertEqual((units.source_line_id, units.release_line_id, units.mapped('code')), (source, release, codes))
        self.assertEqual(production._quality_matrix_checks().quality_state, 'pass')
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=units.lot_id), 3)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, quarantine, lot_id=units.lot_id), 0)
        before = result.release_move_ids
        root._assignment_finalize()
        self.assertEqual(result.release_move_ids, before)

    def test_unit_assigned_mixed_two_bad_lines_use_only_new_case_for_native_scrap(self):
        production, units, quarantine, stock = self._unit_released_order()
        original, snapshot = production.quality_disposition_ids, production.quality_disposition_ids.snapshot
        root, _request = self._unit_assignment(production, units)
        self._unit_scan(root, units, failed=units[-2:].ids)
        root.do_fail()
        alert = root.quality_assignment_alert_id
        result = root.quality_assignment_disposition_id
        self.assertEqual(alert.product_id, production.product_id)
        self.assertEqual(alert.product_tmpl_id, production.product_id.product_tmpl_id)
        self.assertEqual((result.released_qty, result.remaining_qty), (3, 2))
        self.assertFalse(production.quality_production_case_ids)
        self.assertEqual(production.quality_all_production_case_ids, alert)
        self.assertEqual(len(alert._production_residual_scope()), 2)
        alert = self._stage_c_approve(alert)
        alert.action_execute_board_quarantine()
        operations = alert.production_residual_operation_ids
        self.assertEqual(sum(operations.mapped('quantity')), 2)
        self.assertEqual(operations.disposition_id, result)
        self.assertEqual(operations.scrap_id.move_ids.move_line_ids.quality_unit_ids, units[-2:])
        self.assertEqual(units[-2:].mapped('state'), ['scrapped', 'scrapped'])
        self.assertEqual(units[:3].mapped('state'), ['active'] * 3)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=units.lot_id), 3)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, quarantine, lot_id=units.lot_id), 0)
        alert.action_execute_board_quarantine()
        self.assertEqual(alert.production_residual_operation_ids, operations)
        self.assertEqual((production.quality_disposition_ids, original.snapshot), (original, snapshot))
        self.assertEqual(production._quality_matrix_checks().quality_state, 'pass')
        self.assertEqual(root.quality_state, 'fail')

    def test_unit_assigned_all_fail_unbuild_request_has_no_component_movement(self):
        production, units, quarantine, stock = self._unit_released_order(quantity=2)
        root, _request = self._unit_assignment(production, units)
        self._unit_scan(root, units, failed=units.ids)
        root.do_fail()
        alert = self._stage_c_approve(root.quality_assignment_alert_id, decision='unbuild')
        before = self.env['stock.move.line'].search_count([('product_id', '=', production.product_id.id), ('state', '=', 'done')])
        alert.action_execute_board_quarantine()
        self.assertTrue(alert.production_d_requested_at)
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertEqual(self.env['stock.move.line'].search_count([
            ('product_id', '=', production.product_id.id), ('state', '=', 'done')]), before)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=units.lot_id), 0)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, quarantine, lot_id=units.lot_id), 2)
        self.assertEqual(units.mapped('state'), ['active', 'active'])

    def test_unit_assigned_pending_multi_operation_checks_never_release_unchecked_parts(self):
        production, checks, quarantine, stock = self._unit_order(quantity=3, second_check=True)
        checks[:1].action_prepare_unit_labels()
        units = production.quality_unit_ids
        for check in checks:
            self._unit_scan(check, units)
            check.do_pass()
        root, _request = self._unit_assignment(production, units)
        assigned = root._assignment_checks()
        self.assertEqual(len(assigned), 2)
        self.assertEqual(set(production.quality_assigned_check_ids.ids), set(assigned.ids))
        self.assertEqual(set(production.action_open_assigned_inspections()['domain'][0][2]), set(assigned.ids))
        self._unit_scan(assigned[:1], units, failed=units[-1:].ids)
        assigned[:1].do_fail()
        self.assertFalse(root.quality_assignment_disposition_id)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=units.lot_id), 0)
        with self.assertRaises(UserError):
            root.quality_assignment_alert_id._production_residual_scope()
        self._unit_scan(assigned[1:], units.sorted('suffix', reverse=True))
        assigned[1:].do_pass()
        self.assertEqual((root.quality_assignment_disposition_id.released_qty,
                          root.quality_assignment_disposition_id.remaining_qty), (2, 1))
        self.assertEqual(root.quality_assignment_alert_id.production_case_check_ids, assigned)
        self.assertEqual(checks.mapped('quality_state'), ['pass', 'pass'])

    def test_unit_assigned_rejects_reserved_consumed_bad_and_foreign_identity(self):
        production, units, _quarantine, _stock = self._unit_released_order(failed=(3,), quantity=3)
        request = self.env['quality.production.inspection.request'].create({
            'production_id': production.id, 'inspector_id': self.env.uid, 'reason': 'Negative physical selection'})
        move = self._unit_consume_move(production, quantity=1)
        move.select_physical_unit(units[0].code, operation='reserve')
        for unit in (units[0], units[2]):
            with self.assertRaises(UserError), self.cr.savepoint():
                request.write({'code': unit.code})
                request.action_add_code()
        move.select_physical_unit(units[0].code)
        move._action_done()
        with self.assertRaises(UserError), self.cr.savepoint():
            request.write({'code': units[0].code})
            request.action_add_code()
        _other, foreign, _q, _s = self._unit_released_order(quantity=1)
        with self.assertRaises(UserError), self.cr.savepoint():
            request.write({'code': foreign.code})
            request.action_add_code()
        self.assertFalse(request.unit_ids)

    def test_unit_assigned_rejects_forged_metadata_wrong_inspector_and_result_reset(self):
        production, units, _q, _s = self._unit_released_order(quantity=1)
        root, _request = self._unit_assignment(production, units)
        wrong = self._stage_c_user('assigned-other-%s' % root.id, ['quality.group_quality_user'])
        with self.assertRaises(AccessError), self.cr.savepoint():
            root.with_user(wrong).bind_production_unit(units.code, quick_pass=True)
        for values in ({'quality_assignment_scope': {}}, {'quality_assignment_inspector_id': wrong.id},
                       {'quality_assignment_unit_ids': [Command.clear()]}, {'quality_assignment_state': 'processed'}):
            with self.assertRaises(AccessError), self.cr.savepoint():
                root.with_context(quality_vataga_assigned_inspection=True).write(values)
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.env['quality.check'].with_context(quality_vataga_assigned_inspection=True).create({
                'production_id': production.id, 'quality_assignment_root_id': root.id})
        self._unit_scan(root, units)
        root.do_pass()
        with self.assertRaises(AccessError), self.cr.savepoint():
            root.write({'quality_state': 'none'})
        self.assertEqual(root.quality_state, 'pass')

    def test_unit_assigned_ordinary_case_keeps_separate_actors_and_scoped_read_access(self):
        production, units, quarantine, stock = self._unit_released_order(quantity=3)
        root, _request = self._unit_assignment(production, units)
        self._unit_scan(root, units, failed=units[-2:].ids)
        root.do_fail()
        alert = root.quality_assignment_alert_id
        coordinator = self._stage_c_user('assigned-coordinator-%s' % root.id, ['quality.group_quality_manager'])
        master = self._stage_c_user('assigned-master-%s' % root.id, [
            'quality_vataga.group_quality_production_master', 'quality_vataga.group_quality_production_executor',
            'stock.group_stock_user'])
        executor = self._stage_c_user('assigned-executor-%s' % root.id, [
            'quality_vataga.group_quality_production_executor', 'stock.group_stock_user'])
        alert.with_user(coordinator).write({'production_master_id': master.id, 'production_executor_id': executor.id,
            'production_assignment_reason': 'Two different actors on the assigned scope'})
        alert.with_user(master).read(['production_case_mo_id'])
        alert.check_id.with_user(master).read(['name'])
        root.quality_assignment_disposition_id.with_user(master).read(['good_qty', 'bad_qty'])
        alert.with_user(master).write({'decision_type': 'scrap', 'decision_reason': 'Only the new isolated defect',
                                      'reason_id': self._stage_c_root_cause().id})
        alert.with_user(master).action_confirm_ordinary_production()
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(master).action_execute_ordinary_production()
        alert.with_user(executor).action_execute_ordinary_production()
        operations = alert.production_residual_operation_ids
        self.assertEqual(sum(operations.mapped('quantity')), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=units.lot_id), 1)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, quarantine, lot_id=units.lot_id), 0)
        alert.with_user(executor).action_execute_ordinary_production()
        self.assertEqual(alert.production_residual_operation_ids, operations)
        self.assertFalse(production.quality_production_case_ids)

    def test_unit_assigned_disposition_unique_constraints_preserve_original_and_new_scope(self):
        from ..models.production_release import PRODUCTION_DISPOSITION_CONTEXT, PRODUCTION_DISPOSITION_OPERATION
        from ..models.production_assigned_inspection import assignment_context

        production, units, _q, _s = self._unit_released_order(quantity=1)
        root, _request = self._unit_assignment(production, units)
        self._unit_scan(root, units)
        root.do_pass()
        context = assignment_context(self.env)
        context[PRODUCTION_DISPOSITION_CONTEXT] = PRODUCTION_DISPOSITION_OPERATION
        model = self.env['quality.production.disposition'].with_context(context)
        for scope in ({'production_id': production.id}, {'inspection_check_id': root.id}):
            with self.assertRaises(IntegrityError), self.cr.savepoint():
                model.create(dict(scope, snapshot={'immutable': True}, produced_qty=1, good_qty=1,
                                  bad_qty=0, unidentified_qty=0, decided_by_id=self.env.uid))
                self.env.flush_all()
        self.assertEqual(len(production.quality_disposition_ids), 1)
        self.assertEqual(root.quality_assignment_disposition_id.inspection_check_id, root)

    def test_unit_assigned_case_closes_workorder_only_scrap_bypass_before_movement(self):
        production, units, quarantine, stock = self._unit_released_order(quantity=1)
        center = self.env['mrp.workcenter'].create({'name': 'Assigned C safety WO'})
        workorder = self.env['mrp.workorder'].create({'name': 'Assigned C safety operation',
            'production_id': production.id, 'workcenter_id': center.id, 'product_uom_id': production.product_uom_id.id})
        scrap = self.env['stock.scrap'].create({'product_id': production.product_id.id,
            'product_uom_id': production.product_uom_id.id, 'scrap_qty': 1, 'lot_id': units.lot_id.id,
            'location_id': stock.id, 'workorder_id': workorder.id})
        root, _request = self._unit_assignment(production, units)
        self._unit_scan(root, units, failed=units.ids)
        root.do_fail()
        self.assertFalse(production.quality_production_case_ids)
        for method in ('action_validate', 'do_scrap'):
            with self.assertRaises(UserError), self.cr.savepoint():
                getattr(scrap, method)()
        with self.assertRaises(UserError), self.cr.savepoint():
            scrap.write({'workorder_id': False})
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['stock.scrap'].create({'product_id': production.product_id.id,
                'product_uom_id': production.product_uom_id.id, 'scrap_qty': 1, 'lot_id': units.lot_id.id,
                'location_id': quarantine.id, 'workorder_id': workorder.id})
        self.assertEqual(scrap.state, 'draft')
        self.assertFalse(scrap.move_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, quarantine, lot_id=units.lot_id), 1)

    def test_unit_assigned_unidentified_quant_never_releases_completed_pass(self):
        production, units, quarantine, stock = self._unit_released_order(quantity=2)
        root, _request = self._unit_assignment(production, units)
        self._unit_unidentified_quarantine_receipt(production, quarantine)
        self._unit_scan(root, units)
        root.do_pass()
        self.assertEqual(root.quality_state, 'pass')
        self.assertFalse(root.quality_assignment_disposition_id)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, stock, lot_id=units.lot_id), 0)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(production.product_id, quarantine, lot_id=units.lot_id), 3)

    def _unit_order(self, *, second_check=False, numeric=False, input_units=None,
                    quantity=5, tracking='lot', previous_production=None, lot_name='000595'):
        if previous_production:
            original = previous_production
            original_check = original._quality_matrix_checks()[:1]
            quarantine = original.picking_type_id.quality_quarantine_location_id
            stock = original.picking_type_id.warehouse_id.lot_stock_id
        else:
            original, original_check, quarantine, stock = self._create_quarantine_order()
        warehouse = original.picking_type_id.warehouse_id
        cab = self.env['stock.warehouse'].search([('code', '=', 'CAB'),
                                                   ('company_id', '=', original.company_id.id)], limit=1)
        if cab:
            warehouse = cab
            quarantine = cab.manu_type_id.quality_quarantine_location_id
            stock = cab.lot_stock_id
        else:
            warehouse.code = 'CAB'
        original.product_id.write({'quality_partial_production_control': True,
                                   'quality_unit_identity_control': True,
                                   'quality_production_case_control': True, 'tracking': tracking})
        points = original_check.point_id
        points.write({'picking_type_ids': [Command.set(warehouse.manu_type_id.ids)]})
        if numeric:
            self.numeric_line.copy({'quality_point_id': points.id,
                                    'equipment_category_ids': [Command.set(self.no_equipment_category.ids)]})
        if second_check:
            points |= points.copy({'title': 'Друга операція фізичного виробу'})
        if input_units:
            self.env['mrp.bom.line'].create({
                'bom_id': original.bom_id.id, 'product_id': input_units.product_id.id,
                'product_qty': len(input_units) / quantity, 'product_uom_id': self.env.ref('uom.product_uom_unit').id})
        production = self.env['mrp.production'].create({
            'product_id': original.product_id.id, 'product_qty': quantity,
            'product_uom_id': original.product_uom_id.id, 'picking_type_id': warehouse.manu_type_id.id,
            'bom_id': original.bom_id.id,
        })
        self.assertTrue(production.quality_unit_identity_enabled)
        if not previous_production:
            self.assertFalse(original.quality_unit_identity_enabled)
        production.action_confirm()
        if input_units:
            move = production.move_raw_ids.filtered(lambda item: item.product_id == input_units.product_id)
            for unit in input_units:
                move.select_physical_unit(unit.code)
        checks = production.quality_quarantine_check_ids.filtered(lambda check: check.point_id in points)
        for point in points - checks.point_id:
            checks |= self._create_check_for_point(point, production_id=production.id,
                                                   workorder_id=production.workorder_ids.id,
                                                   product_id=production.product_id.id,
                                                   company_id=production.company_id.id)
        lot = self.env['stock.lot'].create({'name': lot_name, 'product_id': production.product_id.id,
                                          'company_id': production.company_id.id})
        production.write({'lot_producing_id': lot.id, 'qty_producing': quantity})
        production.button_mark_done()
        for check in checks:
            check.get_measurement_matrix_data()
        return production, checks.sorted('id'), quarantine, stock

    def _unit_scan(self, check, units, failed=()):
        for unit in units:
            result = check.bind_production_unit(unit.code, quick_pass=unit.id not in failed)
            if unit.id in failed:
                check.update_measurement_visual_result(result['sample_id'], 'no')

    def _unit_released_order(self, failed=(), **options):
        production, check, quarantine, stock = self._unit_order(**options)
        check.action_prepare_unit_labels()
        units = production.quality_unit_ids.sorted('suffix')
        self._unit_scan(check, units, failed=units.filtered(lambda item: item.suffix in failed).ids)
        check.do_fail() if failed else check.do_pass()
        return production, units, quarantine, stock

    def _unit_consume_move(self, production, quantity=2):
        warehouse = production.picking_type_id.warehouse_id
        move = self.env['stock.move'].create({
            'name': 'Explicit physical consumption', 'product_id': production.product_id.id,
            'product_uom': production.product_uom_id.id, 'product_uom_qty': quantity,
            'location_id': warehouse.lot_stock_id.id, 'location_dest_id': production.production_location_id.id,
            'company_id': production.company_id.id})
        move._action_confirm(merge=False)
        return move

    def _unit_continue_order(self, original, units, *, post=True, planned_quantity=None):
        production = self.env['mrp.production'].create({'product_id': original.product_id.id,
            'product_qty': planned_quantity or len(units), 'product_uom_id': original.product_uom_id.id,
            'picking_type_id': original.picking_type_id.id, 'bom_id': original.bom_id.id})
        production.action_confirm()
        checks = production._quality_matrix_checks()
        for point in original.quality_quarantine_point_ids - checks.point_id:
            checks |= self._create_check_for_point(point, production_id=production.id,
                workorder_id=production.workorder_ids.id, product_id=production.product_id.id,
                company_id=production.company_id.id)
        production.action_prepare_unit_continuation()
        for unit in units.sorted('suffix', reverse=True):
            production.move_raw_ids.select_physical_unit(unit.code)
        production.write({'lot_producing_id': units.lot_id.id, 'qty_producing': len(units)})
        if post:
            if planned_quantity and planned_quantity > len(units):
                production.with_context(skip_backorder=True, mo_ids_to_backorder=production.ids).button_mark_done()
            else:
                production.button_mark_done()
            for check in checks:
                check.get_measurement_matrix_data()
        return production, checks, original._quality_quarantine_location(), original.picking_type_id.warehouse_id.lot_stock_id

    def test_unit_continuation_backorder_rejects_reusing_the_released_sibling_id(self):
        original, units, quarantine, stock = self._unit_released_order(quantity=2)
        first, checks, _q, _s = self._unit_continue_order(original, units[:1], planned_quantity=2)
        for check in checks:
            self._unit_scan(check, units[:1])
            check.do_pass()
        self.assertEqual(first.quality_disposition_ids.released_qty, 1)
        backorder = first.procurement_group_id.mrp_production_ids - first
        self.assertEqual(len(backorder), 1)
        self.assertTrue(backorder.quality_unit_continuation)
        self.assertFalse(backorder.move_raw_ids.move_line_ids.quality_unit_ids)
        for operation in ('reserve', 'pick'):
            with self.assertRaises(UserError), self.cr.savepoint():
                backorder.move_raw_ids.select_physical_unit(units[0].code, operation=operation)
        self.assertFalse(backorder.move_raw_ids.move_line_ids.quality_unit_ids)
        # An invalid selection saved before the fix cannot be posted, but can
        # still be removed using the normal unreserve action.
        move = backorder.move_raw_ids
        with patch.object(type(move), '_check_continuation_family_units', lambda *args: None):
            move.select_physical_unit(units[0].code)
        with self.assertRaises(UserError), self.cr.savepoint():
            move._action_done()
        move.select_physical_unit(units[0].code, operation='unreserve')
        self.assertFalse(move.move_line_ids.quality_unit_ids)
        backorder.move_raw_ids.select_physical_unit(units[1].code)
        backorder.write({'qty_producing': 1, 'lot_producing_id': units.lot_id.id})
        backorder.button_mark_done()
        self.assertEqual(backorder.quality_continued_unit_ids, units[1])
        self.assertEqual(first.quality_continued_unit_ids, units[0])
        self.assertEqual(len(original.quality_unit_ids), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, stock, lot_id=units.lot_id), 1)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, quarantine, lot_id=units.lot_id), 1)

    def test_unit_continuation_backorder_cannot_detach_native_family_to_reuse_an_id(self):
        original, units, _q, _s = self._unit_released_order(quantity=2)
        first, _checks, _q, _s = self._unit_continue_order(original, units[:1], planned_quantity=2)
        backorder = first.procurement_group_id.mrp_production_ids - first
        group = backorder.procurement_group_id
        foreign = self.env['procurement.group'].create({'name': 'Unrelated continuation family'})
        for values in ({'procurement_group_id': False}, {'procurement_group_id': foreign.id}, {'backorder_sequence': 0}):
            with self.assertRaises(UserError), self.cr.savepoint():
                backorder.with_context(quality_vataga_unit_continuation=True).write(values)
        self.assertEqual(backorder.procurement_group_id, group)
        self.assertGreater(backorder.backorder_sequence, 0)
        with self.assertRaises(UserError), self.cr.savepoint():
            group.unlink()
        foreign.unlink()
        self.assertFalse(foreign.exists())

    def test_unit_continuation_form_onchange_preserves_only_prepared_native_input(self):
        original, units, _q, _s = self._unit_released_order(quantity=2)
        continued, _checks, _q, _s = self._unit_continue_order(original, units, post=False)
        move = continued.move_raw_ids
        values = {'product_id': continued.product_id.id,
                  'picking_type_id': continued.picking_type_id.id,
                  'quality_unit_continuation': True,
                  'move_raw_ids': [Command.link(move.id)]}
        form = self.env['mrp.production'].new(values, origin=continued)
        self.assertFalse(form._onchange_product_id())
        self.assertEqual(form.move_raw_ids._origin, move)
        self.assertEqual(move.move_line_ids.quality_unit_ids, units)
        # A client flag is not a prepared continuation, even in onchange.
        forged = self.env['mrp.production'].new(values, origin=original)
        self.assertIn('warning', forged._onchange_product_id())
        self.assertFalse(forged.move_raw_ids)
        self.assertEqual(continued.move_raw_ids, move)
        self.assertNotEqual(continued.state, 'done')

    def test_unit_continuation_native_form_saves_workorders_before_stock_selection(self):
        from odoo.tests import Form

        original, units, _q, _s = self._unit_released_order(quantity=2)
        center = self.env['mrp.workcenter'].create({'name': 'Continuation form operation'})
        bom = self.env['mrp.bom'].create({'product_tmpl_id': original.product_id.product_tmpl_id.id,
            'product_qty': 1, 'operation_ids': [Command.create({'name': 'Explicit continuation',
                                                              'workcenter_id': center.id})]})
        continued = self.env['mrp.production'].with_context(**{
            QUARANTINE_CONTEXT: QUARANTINE_OPERATION}).create({'product_id': original.product_id.id,
            'product_qty': 2, 'product_uom_id': original.product_uom_id.id,
            'picking_type_id': original.picking_type_id.id, 'bom_id': bom.id,
            'location_dest_id': original._quality_quarantine_location().id})
        continued.quality_quarantine_point_ids = [Command.set(original.quality_quarantine_point_ids.ids)]
        continued.action_confirm()
        continued.action_prepare_unit_continuation()
        move = continued.move_raw_ids
        self.assertEqual(move.workorder_id, continued.workorder_ids)
        for unit in units:
            move.select_physical_unit(unit.code)
        selected = move.move_line_ids
        with Form(continued) as form:
            form.lot_producing_id = units.lot_id
            form.qty_producing = 2
        self.assertEqual(continued.move_raw_ids, move)
        self.assertEqual(move.move_line_ids, selected)
        self.assertEqual(selected.quality_unit_ids, units)
        continued.button_mark_done()
        self.assertEqual(continued.state, 'done')
        self.assertEqual(continued._quality_scope_units(), units)

    def test_unit_continuation_keeps_identity_lot_and_initial_history_across_three_mos(self):
        original, units, quarantine, stock = self._unit_released_order(quantity=2)
        first_source, first_release, codes = units.source_line_id, units.release_line_id, units.mapped('code')
        original_check = original._quality_matrix_checks()
        count = self.env['quality.production.unit'].search_count([('product_id', '=', original.product_id.id)])
        previous = original
        for _step in range(2):
            continued, checks, _q, _s = self._unit_continue_order(previous, units)
            self.assertFalse(continued.quality_unit_ids)
            self.assertEqual(continued._quality_scope_units(), units)
            self.assertEqual(units.lot_id, continued.lot_producing_id)
            self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, stock,
                lot_id=units.lot_id), 0)
            for check in checks:
                check.action_prepare_unit_labels()
                self._unit_scan(check, units)
                check.do_pass()
            self.assertEqual(continued.quality_disposition_ids.released_qty, 2)
            movements = units.movement_line_ids
            continued.button_mark_done()
            self.assertEqual(units.movement_line_ids, movements)
            previous = continued
        self.assertEqual((units.source_line_id, units.release_line_id, units.mapped('code')),
                         (first_source, first_release, codes))
        self.assertEqual(original_check.quality_state, 'pass')
        self.assertEqual(self.env['quality.production.unit'].search_count([('product_id', '=', original.product_id.id)]), count)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, stock, lot_id=units.lot_id), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, quarantine, lot_id=units.lot_id), 0)
        with self.assertRaises(UserError), self.cr.savepoint():
            continued.write({'lot_producing_id': False})

    def test_unit_continuation_serial_is_conserved_without_changing_tracking(self):
        original, units, _q, stock = self._unit_released_order(quantity=1, tracking='serial')
        previous = original
        for _step in range(2):
            continued, checks, _q, _s = self._unit_continue_order(previous, units)
            self._unit_scan(checks, units)
            checks.do_pass()
            self.assertEqual(continued.quality_disposition_ids.released_qty, 1)
            self.assertEqual(continued.move_raw_ids.move_line_ids.lot_id, original.lot_producing_id)
            previous = continued
        self.assertEqual((len(units), units.product_id.tracking, units.production_id), (1, 'serial', original))
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, stock, lot_id=units.lot_id), 1)

    def test_unit_continuation_cannot_forge_mode_or_change_physical_lot(self):
        original, units, quarantine, stock = self._unit_released_order(quantity=2)
        injected = self.env['mrp.production'].with_context(default_quality_unit_continuation=True,
            default_quality_continued_unit_ids=[Command.set(units.ids)]).create({
                'product_id': original.product_id.id, 'product_qty': 2,
                'product_uom_id': original.product_uom_id.id, 'picking_type_id': original.picking_type_id.id})
        self.assertFalse(injected.quality_unit_continuation)
        self.assertFalse(injected.quality_continued_unit_ids)
        continued, _checks, _q, _s = self._unit_continue_order(original, units, post=False)
        with self.assertRaises(AccessError), self.cr.savepoint():
            continued.with_context(quality_vataga_unit_continuation=True).write({'quality_continued_unit_ids': [Command.set(units.ids)]})
        foreign = units.lot_id.copy({'name': 'Not the same physical lot'})
        continued.lot_producing_id = foreign
        with self.assertRaises(UserError), self.cr.savepoint():
            continued.button_mark_done()
        self.assertNotEqual(continued.state, 'done')
        self.assertEqual(sum(self.env['stock.quant']._gather(original.product_id, stock,
            lot_id=units.lot_id, strict=True).mapped('quantity')), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, quarantine,
            lot_id=foreign), 0)

    def test_unit_continuation_partial_fail_keeps_old_bad_and_scraps_only_new_bad(self):
        original, units, quarantine, stock = self._unit_released_order(failed=(4, 5))
        original_snapshot = original.quality_disposition_ids.snapshot
        continued, check, _q, _s = self._unit_continue_order(original, units[:2])
        self._unit_scan(check, units[:2], failed=units[1].ids)
        check.do_fail()
        disposition = continued.quality_disposition_ids
        self.assertEqual((disposition.produced_qty, disposition.released_qty, disposition.remaining_qty), (2, 1, 1))
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, stock,
            lot_id=units.lot_id), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, quarantine,
            lot_id=units.lot_id), 3)
        alert = self._stage_c_approve(continued.quality_production_case_ids)
        alert.action_execute_board_quarantine()
        operation = alert.production_residual_operation_ids
        self.assertEqual(operation.quantity, 1)
        self.assertEqual(operation.scrap_id.move_ids.move_line_ids.quality_unit_ids, units[1])
        self.assertEqual(units[1].state, 'scrapped')
        self.assertEqual(units[3:].mapped('state'), ['active', 'active'])
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, quarantine,
            lot_id=units.lot_id), 2)
        alert.action_execute_board_quarantine()
        self.assertEqual(alert.production_residual_operation_ids, operation)
        self.assertEqual(original.quality_disposition_ids.snapshot, original_snapshot)
        self.assertEqual((original._quality_matrix_checks().quality_state, check.quality_state), ('fail', 'fail'))
        old_alert = self._stage_c_approve(original.quality_production_case_ids)
        old_alert.action_execute_board_quarantine()
        self.assertEqual(old_alert.production_residual_operation_ids.quantity, 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, quarantine,
            lot_id=units.lot_id), 0)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, stock,
            lot_id=units.lot_id), 2)

    def _unit_unidentified_quarantine_receipt(self, production, quarantine):
        # Real native movement emulates an independent, unlabelled receipt.
        # The private quarantine token belongs only to this isolated fixture.
        move = self.env['stock.move'].with_context(**{
            QUARANTINE_CONTEXT: QUARANTINE_OPERATION}).create({
                'name': 'Independent unidentified quarantine receipt', 'product_id': production.product_id.id,
                'product_uom': production.product_uom_id.id, 'product_uom_qty': 1,
                'location_id': self.env.ref('stock.stock_location_suppliers').id,
                'location_dest_id': quarantine.id, 'company_id': production.company_id.id})
        move._action_confirm(merge=False)
        move.move_line_ids.unlink()
        move.write({'move_line_ids': [Command.create(dict(move._prepare_move_line_vals(quantity=1),
            lot_id=production._quality_scope_units().lot_id.id))], 'picked': True})
        move._action_done()
        return move

    def test_unit_continuation_unidentified_quant_blocks_release_and_residual_execution(self):
        original, units, quarantine, stock = self._unit_released_order(failed=(4, 5))
        alert = self._stage_c_approve(original.quality_production_case_ids)
        self._unit_unidentified_quarantine_receipt(original, quarantine)
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.action_execute_board_quarantine()
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, quarantine,
            lot_id=units.lot_id), 3)
        continued, check, _q, _s = self._unit_continue_order(original, units[:2])
        self._unit_scan(check, units[:2])
        check.do_pass()
        self.assertEqual(check.quality_state, 'pass')
        self.assertFalse(continued.quality_disposition_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, stock,
            lot_id=units.lot_id), 1)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, quarantine,
            lot_id=units.lot_id), 5)

    def test_unit_continuation_legacy_origin_proofs_require_no_invented_backfill(self):
        original, units, quarantine, stock = self._unit_released_order(failed=(4, 5))
        from ..models.production_unit_identity import identity_context
        # Emulate the exact .60-.63 representation in an isolated transaction:
        # canonical source/release pointers exist; newer cursor/M2M do not.
        units.with_context(identity_context(self.env)).write({'current_line_id': False})
        lines = units.source_line_id | units.release_line_id
        self.cr.execute('DELETE FROM quality_unit_move_line_rel WHERE line_id IN %s', [tuple(lines.ids)])
        self.env.invalidate_all()
        continued, check, _q, _s = self._unit_continue_order(original, units[:2])
        self._unit_scan(check, units[:2], failed=units[1].ids)
        check.do_fail()
        self.assertEqual(continued.quality_disposition_ids.released_qty, 1)
        self.assertFalse(original.move_finished_ids.move_line_ids.quality_unit_ids)
        self.assertEqual(units.production_id, original)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, stock,
            lot_id=units.lot_id), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, quarantine,
            lot_id=units.lot_id), 3)

    def test_unit_continuation_same_sku_cannot_manufacture_replacement_ids(self):
        original, units, quarantine, stock = self._unit_released_order(quantity=2)
        production = self.env['mrp.production'].create({'product_id': original.product_id.id,
            'product_qty': 2, 'product_uom_id': original.product_uom_id.id,
            'picking_type_id': original.picking_type_id.id})
        production.action_confirm()
        move = self.env['stock.move'].create(production._get_move_raw_values(
            original.product_id, 2, original.product_uom_id))
        move._action_confirm(merge=False)
        for unit in units:
            move.select_physical_unit(unit.code)
        production.write({'qty_producing': 2, 'lot_producing_id': units.lot_id.id})
        with self.assertRaisesRegex(UserError, 'явного режиму'), self.cr.savepoint():
            production.button_mark_done()
        self.assertFalse(production._quality_scope_units())
        self.assertEqual(sum(self.env['stock.quant']._gather(original.product_id, stock,
            lot_id=units.lot_id, strict=True).mapped('quantity')), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(original.product_id, quarantine,
            lot_id=units.lot_id), 0)

    def test_unit_stock_reservation_and_pick_are_explicit_and_idempotent(self):
        production, units, _q, stock = self._unit_released_order()
        move = self._unit_consume_move(production)
        self.assertTrue(move.quality_unit_tracking_required)
        move._action_assign()
        self.assertFalse(move.move_line_ids)
        result = move.select_physical_unit(units[0].code, operation='reserve')
        line = move.move_line_ids
        self.assertEqual((line.quantity, line.quality_unit_ids, line.picked), (1, units[0], False))
        self.assertEqual(move.select_physical_unit(units[0].code, operation='reserve'), result)
        self.assertEqual(move.move_line_ids, line)
        move.select_physical_unit(units[0].code, operation='pick')
        self.assertTrue(line.picked)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=production.lot_producing_id), 4)
        move.select_physical_unit(units[0].code, operation='unreserve')
        self.assertFalse(move.move_line_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=production.lot_producing_id), 5)

    def test_unit_stock_consumes_only_scanned_items_and_rejects_reuse(self):
        production, units, _q, stock = self._unit_released_order()
        move = self._unit_consume_move(production)
        for unit in units[:2]:
            move.select_physical_unit(unit.code)
        move._action_done()
        self.assertEqual(move.state, 'done')
        self.assertEqual(move.move_line_ids.quality_unit_ids, units[:2])
        self.assertEqual(len(move.move_line_ids), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=production.lot_producing_id), 3)
        self.assertEqual(set(units[:2].mapped('current_line_id')), set(move.move_line_ids))
        again = self._unit_consume_move(production)
        with self.assertRaises(UserError), self.cr.savepoint():
            again.select_physical_unit(units[0].code)
        self.assertFalse(again.move_line_ids)
        with self.assertRaises(UserError), self.cr.savepoint():
            move.write({'raw_material_production_id': production.id})

    def test_unit_stock_bad_and_retired_items_cannot_be_selected(self):
        production, units, _q, _s = self._unit_released_order(failed=(4, 5))
        move = self._unit_consume_move(production)
        for unit in units[3:]:
            with self.assertRaises(UserError), self.cr.savepoint():
                move.select_physical_unit(unit.code)
        alert = self._stage_c_approve(production.quality_production_case_ids)
        alert.action_execute_board_quarantine()
        self.assertEqual(units[3:].mapped('state'), ['scrapped', 'scrapped'])
        for unit in units[3:]:
            with self.assertRaises(UserError), self.cr.savepoint():
                move.select_physical_unit(unit.code)
        self.assertFalse(move.move_line_ids)

    def test_unit_stock_direct_quantity_lot_and_identity_substitution_are_rejected(self):
        production, units, _q, stock = self._unit_released_order()
        move = self._unit_consume_move(production)
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['stock.move.line'].create(dict(move._prepare_move_line_vals(quantity=1),
                                                   lot_id=units.lot_id.id))
        self.assertFalse(move.move_line_ids)
        move.select_physical_unit(units[0].code)
        line = move.move_line_ids
        other_lot = self.env['stock.lot'].create({'name': 'Wrong physical lot',
            'product_id': production.product_id.id, 'company_id': production.company_id.id})
        other_product = self.env['product.product'].create({'name': 'Wrong physical product', 'type': 'product'})
        other_move = self._unit_consume_move(production)
        for values in ({'quantity': 2}, {'quantity': 0}, {'lot_id': other_lot.id},
                       {'product_id': other_product.id}, {'move_id': other_move.id}):
            with self.assertRaises(UserError), self.cr.savepoint():
                line.write(values)
        with self.assertRaises(AccessError), self.cr.savepoint():
            line.with_context(quality_vataga_unit_stock=True).write({'quality_unit_ids': [Command.set(units[1].ids)]})
        with self.assertRaises(AccessError), self.cr.savepoint():
            move.write({'quality_unit_tracking_required': False})
        self.assertEqual((line.quantity, line.lot_id, line.quality_unit_ids), (1, units.lot_id, units[0]))
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=units.lot_id), 4)

    def test_unit_stock_reservation_cannot_be_stolen_by_another_move(self):
        production, units, _q, _s = self._unit_released_order()
        first = self._unit_consume_move(production)
        second = self._unit_consume_move(production)
        first.select_physical_unit(units[0].code)
        with self.assertRaises(UserError), self.cr.savepoint():
            second.select_physical_unit(units[0].code)
        self.assertFalse(second.move_line_ids)
        first._action_cancel()
        second.select_physical_unit(units[0].code)
        self.assertEqual(second.move_line_ids.quality_unit_ids, units[0])

    def test_unit_stock_direct_terminal_state_and_line_posting_are_rejected(self):
        production, units, _q, stock = self._unit_released_order()
        move = self._unit_consume_move(production)
        move.select_physical_unit(units[0].code)
        for state in ('done', 'cancel'):
            with self.assertRaises(UserError), self.cr.savepoint():
                move.with_context(quality_vataga_unit_posting=True).write({'state': state})
            with self.assertRaises(UserError), self.cr.savepoint():
                move.move_line_ids.write({'state': state})
        with self.assertRaises(UserError), self.cr.savepoint():
            move.move_line_ids._action_done()
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=units.lot_id), 4)
        self.assertEqual(move.move_line_ids.quality_unit_ids, units[0])
        self.assertEqual(units[0]._current_stock_line(), units[0].release_line_id)
        move._action_done()
        with self.assertRaises(UserError), self.cr.savepoint():
            move.write({'state': 'confirmed'})

    def test_unit_stock_partial_native_move_leaves_unselected_units_available(self):
        production, units, _q, stock = self._unit_released_order()
        move = self._unit_consume_move(production, quantity=5)
        for unit in units[:2]:
            move.select_physical_unit(unit.code)
        move._action_done()
        self.assertEqual(move.quantity, 2)
        self.assertEqual(move.move_line_ids.quality_unit_ids, units[:2])
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=units.lot_id), 3)
        next_move = self._unit_consume_move(production, quantity=3)
        for unit in units[2:]:
            next_move.select_physical_unit(unit.code)
        self.assertEqual(next_move.move_line_ids.quality_unit_ids, units[2:])

    def test_unit_stock_scanned_units_keep_two_distinct_native_lots(self):
        first, units1, _q, stock = self._unit_released_order(quantity=2)
        second, units2, _q2, _s2 = self._unit_released_order(
            quantity=2, previous_production=first, lot_name='000596')
        self.assertEqual(first.product_id, second.product_id)
        move = self._unit_consume_move(first, quantity=2)
        for unit in units1[:1] | units2[:1]:
            move.select_physical_unit(unit.code)
        self.assertEqual(len(move.move_line_ids), 2)
        self.assertEqual(move.move_line_ids.lot_id, units1.lot_id | units2.lot_id)
        move._action_done()
        for units in (units1, units2):
            self.assertEqual(self.env['stock.quant']._get_available_quantity(
                first.product_id, stock, lot_id=units.lot_id), 1)

    def test_unit_stock_native_serial_remains_one_physical_item(self):
        production, units, _q, stock = self._unit_released_order(quantity=1, tracking='serial')
        self.assertEqual(len(units), 1)
        self.assertEqual(production.product_id.tracking, 'serial')
        move = self._unit_consume_move(production, quantity=1)
        move.select_physical_unit(units.code)
        self.assertEqual((move.move_line_ids.quantity, move.move_line_ids.lot_id), (1, units.lot_id))
        move._action_done()
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=units.lot_id), 0)
        with self.assertRaises(UserError), self.cr.savepoint():
            self._unit_consume_move(production, quantity=1).select_physical_unit(units.code)
        self.assertEqual(production.product_id.tracking, 'serial')

    def test_unit_stock_posted_scrap_destination_retires_only_selected_identity(self):
        production, units, _q, stock = self._unit_released_order()
        move = self._unit_consume_move(production, quantity=1)
        move.location_dest_id = self.env['stock.scrap'].new({
            'product_id': production.product_id.id, 'company_id': production.company_id.id}).scrap_location_id
        move.select_physical_unit(units[0].code)
        move._action_done()
        self.assertEqual((units[0].state, units[0].terminal_line_id), ('scrapped', move.move_line_ids))
        self.assertEqual(units[1:].mapped('state'), ['active'] * 4)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=units.lot_id), 4)
        with self.assertRaises(UserError), self.cr.savepoint():
            units[0].action_print_labels()
        with self.assertRaises(UserError), self.cr.savepoint():
            self._unit_consume_move(production, quantity=1).select_physical_unit(units[0].code)

    def test_unit_stock_quant_and_inventory_cannot_bypass_physical_selection(self):
        production, units, _q, stock = self._unit_released_order()
        quant = self.env['stock.quant']._gather(production.product_id, stock, lot_id=units.lot_id, strict=True)
        for values in ({'quantity': 99}, {'reserved_quantity': 1}, {'inventory_quantity': 0}):
            with self.assertRaises(UserError), self.cr.savepoint():
                quant.with_context(quality_vataga_unit_stock=True).write(values)
        with self.assertRaises(UserError), self.cr.savepoint():
            quant.unlink()
        self.assertEqual((sum(quant.mapped('quantity')), sum(quant.mapped('reserved_quantity'))), (5, 0))
        for disabled in (False, 0, None):
            with self.assertRaises(UserError), self.cr.savepoint():
                production.product_id.write({'quality_unit_identity_control': disabled})

    def test_unit_stock_ordinary_unidentified_product_keeps_native_stock_flow(self):
        production, _units, _q, stock = self._unit_released_order()
        ordinary = self.env['product.product'].create({'name': 'Uncontrolled ordinary stock', 'type': 'product'})
        self.env['stock.quant']._update_available_quantity(ordinary, stock, 5)
        move = self.env['stock.move'].create({
            'name': 'Unchanged native flow', 'product_id': ordinary.id, 'product_uom': ordinary.uom_id.id,
            'product_uom_qty': 2, 'location_id': stock.id,
            'location_dest_id': production.production_location_id.id, 'company_id': production.company_id.id})
        move._action_confirm(merge=False)
        move._action_assign()
        self.assertFalse(move.quality_unit_tracking_required)
        self.assertEqual(move.quantity, 2)
        move.picked = True
        move._action_done()
        self.assertEqual(self.env['stock.quant']._get_available_quantity(ordinary, stock), 3)
        self.assertFalse(move.move_line_ids.quality_unit_ids)

    def test_unit_stock_historical_unidentified_exit_does_not_invent_unit_availability(self):
        production, units, _q, _s = self._unit_released_order()
        from ..models.production_unit_identity import identity_context
        units.sudo().with_context(identity_context(self.env)).write({'current_line_id': False})
        # Emulate one real .63-era move before physical selection existed.
        with patch.object(type(self.env['stock.move']), '_unit_selection_scope', lambda move: False):
            historical = self._unit_consume_move(production, quantity=1)
            historical.write({'move_line_ids': [Command.create(dict(
                historical._prepare_move_line_vals(quantity=1), lot_id=units.lot_id.id))], 'picked': True})
            historical._action_done()
        current = self._unit_consume_move(production, quantity=1)
        with self.assertRaises(UserError), self.cr.savepoint():
            current.select_physical_unit(units[0].code)
        self.assertFalse(current.move_line_ids)

    def test_unit_stock_nested_relational_create_cannot_forge_scanned_identity(self):
        production, units, _q, stock = self._unit_released_order()
        move = self._unit_consume_move(production)
        ordinary = self.env['product.product'].create({'name': 'Ordinary outer line', 'type': 'product'})
        nested = dict(move._prepare_move_line_vals(quantity=1), lot_id=units.lot_id.id,
                      quality_unit_ids=[Command.set(units[0].ids)])
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.env['stock.move.line'].create({
                'product_id': ordinary.id, 'product_uom_id': ordinary.uom_id.id,
                'company_id': production.company_id.id,
                'location_id': stock.id, 'location_dest_id': production.production_location_id.id,
                'quantity': 0, 'consume_line_ids': [Command.create(nested)]})
        self.assertFalse(move.move_line_ids)

    def test_unit_stock_context_defaults_cannot_assign_ids_or_change_quants(self):
        production, units, _q, stock = self._unit_released_order()
        move = self._unit_consume_move(production)
        values = dict(move._prepare_move_line_vals(quantity=1), lot_id=units.lot_id.id)
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.env['stock.move.line'].with_context(
                default_quality_unit_ids=[Command.set(units[0].ids)]).create(values)
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['stock.move.line'].with_context(
                default_quality_unit_tracking_required=False).create(values)
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['stock.quant'].with_context(default_product_id=production.product_id.id,
                default_location_id=stock.id, default_lot_id=units.lot_id.id).create({'quantity': 99})
        ordinary = self.env['product.product'].create({'name': 'Outer context line', 'type': 'product'})
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['stock.move.line'].with_context(
                default_produce_line_ids=[Command.link(production.move_finished_ids.move_line_ids.id)]).create({
                    'product_id': ordinary.id, 'product_uom_id': ordinary.uom_id.id,
                    'company_id': production.company_id.id, 'location_id': stock.id,
                    'location_dest_id': production.production_location_id.id, 'quantity': 0})
        self.assertFalse(move.move_line_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=units.lot_id), 5)

    def test_unit_stock_label_defaults_cannot_create_stock_proofs(self):
        production, check, _q, _s = self._unit_order()
        source = production.move_finished_ids.move_line_ids
        check.with_context(default_current_line_id=source.id, default_source_line_id=source.id,
            default_release_line_id=source.id, default_terminal_line_id=source.id,
            default_movement_line_ids=[Command.link(source.id)], default_state='scrapped').action_prepare_unit_labels()
        units = production.quality_unit_ids
        self.assertEqual(len(units), 5)
        self.assertEqual(units.mapped('state'), ['active'] * 5)
        self.assertFalse(units.current_line_id | units.source_line_id | units.release_line_id | units.terminal_line_id)
        self.assertFalse(units.movement_line_ids)
        self.assertFalse(units.parent_ids)
        self.assertFalse(check.sample_ids.unit_id)

    def test_unit_stock_genealogy_uses_only_real_consumption_and_gates_release(self):
        parent_mo, parents, _q, _s = self._unit_released_order()
        child_mo, check, quarantine, stock = self._unit_order(input_units=parents)
        self.assertEqual(child_mo.move_raw_ids.filtered(lambda move: move.state == 'done').move_line_ids.quality_unit_ids, parents)
        output = child_mo.move_finished_ids.move_line_ids
        consumed = child_mo.move_raw_ids.move_line_ids
        for line, field in ((output, 'consume_line_ids'), (consumed, 'produce_line_ids')):
            with self.assertRaises(UserError), self.cr.savepoint():
                line.write({field: [Command.clear()]})
        check.action_prepare_unit_labels()
        children = child_mo.quality_unit_ids.sorted('suffix')
        self.assertFalse(children & parents)
        self.assertNotEqual(children.product_id, parents.product_id)
        self._unit_scan(check, children)
        check.do_pass()
        self.assertFalse(child_mo.quality_disposition_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            child_mo.product_id, stock, lot_id=children.lot_id), 0)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            child_mo.product_id, quarantine, lot_id=children.lot_id), 5)
        for child, parent in zip(children, parents.sorted('suffix', reverse=True)):
            child.bind_consumed_parent(parent.code)
        self.assertEqual(child_mo.quality_disposition_ids.released_qty, 5)
        self.assertEqual(children.parent_ids, parents)
        previous = children[0].bind_consumed_parent(parents[-1].code)
        self.assertEqual(previous['result'], parents[-1].name)
        self.assertEqual(check.quality_state, 'pass')
        self.assertEqual(parent_mo.quality_disposition_ids.released_qty, 5)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            parent_mo.product_id, stock, lot_id=parents.lot_id), 0)
        with self.assertRaises(UserError), self.cr.savepoint():
            self._unit_consume_move(parent_mo).select_physical_unit(parents[0].code)
        with self.assertRaises(UserError), self.cr.savepoint():
            children[0].bind_consumed_parent(parents[0].code)

    def test_unit_stock_same_consumed_parent_cannot_belong_to_two_children(self):
        _source, parents, _q, _s = self._unit_released_order()
        production, check, _quarantine, _stock = self._unit_order(input_units=parents)
        check.action_prepare_unit_labels()
        children = production.quality_unit_ids.sorted('suffix')
        first_parent = parents.sorted('suffix')[:1]
        children[0].bind_consumed_parent(first_parent.code)
        with self.assertRaises(UserError), self.cr.savepoint():
            children[1].bind_consumed_parent(first_parent.code)
        self.assertEqual(children[0].parent_ids, first_parent)
        self.assertFalse(children[1].parent_ids)
        self.assertFalse(production.quality_disposition_ids)

    def test_unit_stock_legacy_duplicate_parentage_blocks_release_without_rewriting_history(self):
        from ..models.production_unit_identity import identity_context
        _source, parents, _q, _s = self._unit_released_order()
        production, check, quarantine, stock = self._unit_order(input_units=parents)
        check.action_prepare_unit_labels()
        children = production.quality_unit_ids.sorted('suffix')
        ordered = parents.sorted('suffix')
        # Represent pre-existing ambiguous metadata. There is no public write
        # path for this; no automatic historical allocation is manufactured.
        for index, child in enumerate(children):
            selected = ordered[index] | (ordered[0] if index == 1 else ordered.browse())
            child.with_context(identity_context(self.env)).write({'parent_ids': [Command.set(selected.ids)]})
        frozen = {child.id: child.parent_ids.ids for child in children}
        self._unit_scan(check, children)
        check.do_pass()
        self.assertEqual(check.quality_state, 'pass')
        self.assertFalse(production.quality_disposition_ids)
        self.assertEqual({child.id: child.parent_ids.ids for child in children}, frozen)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, quarantine, lot_id=children.lot_id), 5)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=children.lot_id), 0)

    def test_unit_stock_native_mrp_backorder_preserves_only_picked_ids(self):
        parent, units, quarantine, stock = self._unit_released_order()
        product = self.env['product.product'].create({'name': 'Physical backorder output', 'type': 'product',
            'tracking': 'lot', 'quality_partial_production_control': True,
            'quality_production_case_control': True, 'quality_unit_identity_control': True})
        bom = self.env['mrp.bom'].create({'product_tmpl_id': product.product_tmpl_id.id,
            'product_uom_id': product.uom_id.id, 'product_qty': 1,
            'bom_line_ids': [Command.create({'product_id': parent.product_id.id,
                'product_qty': 1, 'product_uom_id': parent.product_id.uom_id.id})]})
        production = self.env['mrp.production'].create({'product_id': product.id, 'product_qty': 3,
            'product_uom_id': product.uom_id.id, 'bom_id': bom.id,
            'picking_type_id': parent.picking_type_id.id})
        production.action_confirm()
        for unit in units[:2]:
            production.move_raw_ids.select_physical_unit(unit.code)
        lot = self.env['stock.lot'].create({'name': 'Physical partial output', 'product_id': product.id,
                                          'company_id': production.company_id.id})
        production.write({'qty_producing': 2, 'lot_producing_id': lot.id})
        production.with_context(skip_backorder=True, mo_ids_to_backorder=production.ids).button_mark_done()
        self.assertEqual(production.state, 'done')
        self.assertEqual((production.product_qty, production.move_raw_ids.quantity), (2, 2))
        self.assertEqual(production.move_raw_ids.move_line_ids.quality_unit_ids, units[:2])
        backorder = production.procurement_group_id.mrp_production_ids - production
        self.assertEqual(len(backorder), 1)
        self.assertEqual(backorder.product_qty, 1)
        self.assertFalse(backorder.move_raw_ids.move_line_ids.quality_unit_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            parent.product_id, stock, lot_id=units.lot_id), 3)
        with self.assertRaises(UserError), self.cr.savepoint():
            backorder.move_raw_ids.select_physical_unit(units[0].code)
        backorder.move_raw_ids.select_physical_unit(units[2].code)
        next_lot = lot.copy({'name': 'Physical backorder output'})
        backorder.write({'qty_producing': 1, 'lot_producing_id': next_lot.id})
        backorder.button_mark_done()
        self.assertEqual(backorder.state, 'done')
        self.assertEqual(backorder.move_raw_ids.move_line_ids.quality_unit_ids, units[2])
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            parent.product_id, stock, lot_id=units.lot_id), 2)

    def test_unit_labels_created_once_for_two_operations_without_row_binding(self):
        production, checks, _q, _s = self._unit_order(second_check=True)
        for check in checks:
            check.action_prepare_unit_labels()
        units = production.quality_unit_ids
        self.assertEqual(len(units), 5)
        self.assertEqual(units.mapped('name'), ['000595-001', '000595-002', '000595-003', '000595-004', '000595-005'])
        self.assertEqual(len(set(units.mapped('code'))), 5)
        self.assertFalse(checks.sample_ids.unit_id)
        for check in checks:
            check.action_prepare_unit_labels()
        self.assertEqual(production.quality_unit_ids, units)
        self.assertEqual(production.product_id.tracking, 'lot')

    def test_unit_two_operations_reordered_release_only_intersection_pass(self):
        production, checks, quarantine, stock = self._unit_order(second_check=True)
        checks[0].action_prepare_unit_labels()
        units = production.quality_unit_ids.sorted('suffix')
        self._unit_scan(checks[0], units, failed=units[3].ids)
        checks[0].do_fail()
        self.assertFalse(production.quality_disposition_ids)
        self._unit_scan(checks[1], units.sorted('suffix', reverse=True), failed=units[4].ids)
        checks[1].do_fail()
        disposition = production.quality_disposition_ids
        self.assertEqual((disposition.produced_qty, disposition.good_qty, disposition.bad_qty,
                          disposition.released_qty, disposition.remaining_qty), (5, 3, 2, 3, 2))
        self.assertEqual(units.filtered('release_line_id'), units[:3])
        self.assertEqual(units.source_line_id, production.move_finished_ids.move_line_ids)
        self.assertEqual(set(checks.mapped('quality_state')), {'fail'})
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, quarantine, lot_id=production.lot_producing_id), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=production.lot_producing_id), 3)
        before = disposition.release_move_ids
        production._quality_release_if_passed()
        self.assertEqual(disposition.release_move_ids, before)

    def test_unit_missing_scan_blocks_direct_final_state(self):
        production, check, _q, _s = self._unit_order()
        check.action_prepare_unit_labels()
        with self.assertRaises(UserError), self.cr.savepoint():
            sample = check.sample_ids[0]
            check.update_measurement_visual_result(sample.id, 'yes')
        for state in ('pass', 'fail'):
            with self.assertRaises(UserError), self.cr.savepoint():
                check.write({'quality_state': state})
        self.assertFalse(production.quality_disposition_ids)
        self.assertEqual(check.quality_state, 'none')

    def test_unit_incomplete_visual_fail_is_rejected_before_freezing_matrix(self):
        production, check, quarantine, stock = self._unit_order()
        check.action_prepare_unit_labels()
        units = production.quality_unit_ids.sorted('suffix')
        self._unit_scan(check, units[:4], failed=units[3].ids)
        last = check.bind_production_unit(units[4].code)
        for finalize in (lambda: check.write({'quality_state': 'fail'}), check.do_fail):
            with self.assertRaises(UserError), self.cr.savepoint():
                finalize()
        self.assertEqual(check.quality_state, 'none')
        self.assertFalse(production.quality_disposition_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=production.lot_producing_id), 0)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, quarantine, lot_id=production.lot_producing_id), 5)
        check.update_measurement_visual_result(last['sample_id'], 'no')
        check.do_fail()
        self.assertEqual((production.quality_disposition_ids.released_qty,
                          production.quality_disposition_ids.remaining_qty), (3, 2))

    def test_unit_incomplete_numeric_fail_does_not_freeze_unchecked_values(self):
        production, check, _q, _s = self._unit_order(numeric=True)
        check.action_prepare_unit_labels()
        self._unit_scan(check, production.quality_unit_ids)
        column = check.measurement_column_ids
        accepted = str((column.min_tolerance + column.max_tolerance) / 2)
        for sample in check.sample_ids[:4]:
            check.update_measurement_value(sample.measurement_value_ids.id, {'numeric_input': accepted})
        for finalize in (lambda: check.write({'quality_state': 'fail'}), check.do_fail):
            with self.assertRaises(UserError), self.cr.savepoint():
                finalize()
        self.assertEqual(check.quality_state, 'none')
        self.assertFalse(production.quality_disposition_ids)
        check.update_measurement_value(check.sample_ids[-1].measurement_value_ids.id, {'numeric_input': '25'})
        check.do_fail()
        self.assertEqual((production.quality_disposition_ids.released_qty,
                          production.quality_disposition_ids.remaining_qty), (4, 1))

    def test_unit_public_write_create_and_context_boolean_cannot_forge_identity(self):
        production, check, _q, _s = self._unit_order()
        check.action_prepare_unit_labels()
        unit = production.quality_unit_ids[0]
        for values in ({'name': 'FORGED'}, {'state': 'scrapped'}, {'source_line_id': False}):
            with self.assertRaises(AccessError), self.cr.savepoint():
                unit.with_context(quality_vataga_unit_identity=True).write(values)
        with self.assertRaises(AccessError), self.cr.savepoint():
            unit.copy()
        with self.assertRaises(UserError), self.cr.savepoint():
            unit.unlink()
        for context in ({}, {'quality_vataga_unit_identity': True}):
            with self.assertRaises(UserError), self.cr.savepoint():
                check.sample_ids[0].sudo().with_context(**context).write({'unit_id': unit.id})
        self.assertFalse(check.sample_ids.unit_id)

    def test_unit_scan_is_idempotent_and_explicit_rebinding_is_rejected(self):
        production, check, _q, _s = self._unit_order()
        check.action_prepare_unit_labels()
        units = production.quality_unit_ids
        first = check.bind_production_unit(units[0].code, quick_pass=True)
        self.assertEqual(check.bind_production_unit(units[0].code, quick_pass=True), first)
        self.assertEqual(check.sample_ids.unit_id, units[0])
        with self.assertRaises(UserError), self.cr.savepoint():
            check.bind_production_unit(units[1].code, sample_id=first['sample_id'])
        self.assertEqual(check.sample_ids.unit_id, units[0])

    def test_unit_unknown_foreign_and_wrong_sample_scans_are_rejected(self):
        production, check, _q, _s = self._unit_order()
        check.action_prepare_unit_labels()
        other, foreign, _q2, _s2 = self._unit_order()
        foreign.action_prepare_unit_labels()
        for code, sample in [('QVU:UNKNOWN', False), (other.quality_unit_ids[0].code, False),
                             (production.quality_unit_ids[0].code, foreign.sample_ids[0].id)]:
            with self.assertRaises(UserError), self.cr.savepoint():
                check.bind_production_unit(code, sample_id=sample)
        self.assertFalse(check.sample_ids.unit_id)

    def test_unit_quick_pass_preserves_numeric_gates_and_fail(self):
        production, check, _q, _s = self._unit_order(numeric=True)
        check.action_prepare_unit_labels()
        first = check.bind_production_unit(production.quality_unit_ids[0].code, quick_pass=True)
        sample = check.sample_ids.filtered(lambda item: item.id == first['sample_id'])
        self.assertEqual(sample.visual_result, 'yes')
        self.assertEqual(sample.sample_result, 'pending')
        self.assertFalse(sample.measurement_value_ids.has_numeric_value)
        check.update_measurement_value(sample.measurement_value_ids.id, {'numeric_input': '25'})
        self.assertEqual(sample.sample_result, 'fail')
        with self.assertRaises(UserError), self.cr.savepoint():
            check.bind_production_unit(sample.unit_id.code, quick_pass=True)
        self.assertEqual(sample.measurement_value_ids.numeric_value, 25)
        self.assertEqual(sample.sample_result, 'fail')

    def test_unit_visual_fail_is_not_erased_by_quick_pass(self):
        production, check, _q, _s = self._unit_order()
        check.action_prepare_unit_labels()
        result = check.bind_production_unit(production.quality_unit_ids[0].code)
        check.update_measurement_visual_result(result['sample_id'], 'no')
        with self.assertRaises(UserError), self.cr.savepoint():
            check.bind_production_unit(production.quality_unit_ids[0].code, quick_pass=True)
        self.assertEqual(check.sample_ids[0].visual_result, 'no')

    def test_unit_pending_operation_releases_no_unchecked_quantity(self):
        production, checks, _q, stock = self._unit_order(second_check=True)
        checks[0].action_prepare_unit_labels()
        self._unit_scan(checks[0], production.quality_unit_ids)
        checks[0].do_pass()
        self.assertFalse(production.quality_disposition_ids)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=production.lot_producing_id), 0)

    def test_unit_all_pass_full_release_keeps_five_unique_labels(self):
        production, check, _q, _s = self._unit_order()
        check.action_prepare_unit_labels()
        self._unit_scan(check, production.quality_unit_ids)
        check.do_pass()
        self.assertEqual(production.quality_disposition_ids.released_qty, 5)
        self.assertEqual(len(production.quality_unit_ids.filtered('release_line_id')), 5)
        with self.assertRaises(UserError), self.cr.savepoint():
            check.bind_production_unit(production.quality_unit_ids[0].code, quick_pass=True)

    def test_unit_all_fail_retains_five_identified_units(self):
        production, check, _q, _s = self._unit_order()
        check.action_prepare_unit_labels()
        self._unit_scan(check, production.quality_unit_ids, failed=production.quality_unit_ids.ids)
        check.do_fail()
        self.assertEqual((production.quality_disposition_ids.bad_qty,
                          production.quality_disposition_ids.released_qty), (5, 0))
        self.assertFalse(production.quality_unit_ids.release_line_id)

    def test_unit_critical_C_without_MRB_configuration_has_no_single_vote_fallback(self):
        production, check, quarantine, stock = self._unit_order()
        check.action_prepare_unit_labels()
        units = production.quality_unit_ids.sorted('suffix')
        self._unit_scan(check, units, failed=units[3:].ids)
        check.do_fail()
        board = self._stage_c_user('unconfigured-board-%s' % production.id,
                                  ['quality.group_quality_manager', 'stock.group_stock_user'])
        master = self._stage_c_user('unconfigured-master-%s' % production.id,
                                   ['quality_vataga.group_quality_production_master'])
        alert = production.quality_production_case_ids.with_user(board)
        self.assertFalse(alert.team_id.quality_mrb_category_id)
        self.assertFalse(alert.quality_mrb_required)
        alert.write({'decision_type': 'scrap', 'approval_user_id': board.id,
                     'reason_id': self._stage_c_root_cause().id,
                     'production_master_id': master.id,
                     'production_assignment_reason': 'Isolated configuration-negative case',
                     'decision_reason': 'Only the two proven bad pieces'})
        for operation in (alert.with_user(master).action_send_for_board_approval,
                          alert.action_approve_technical_board, alert.action_execute_board_quarantine):
            with self.assertRaisesRegex(UserError, 'Налаштуйте'), self.cr.savepoint():
                operation()
        self.assertFalse(alert.quality_mrb_request_id)
        self.assertFalse(alert.production_current_decision_id)
        self.assertFalse(alert.production_residual_operation_ids)
        for location, quantity in ((stock, 3), (quarantine, 2)):
            self.assertEqual(self.env['stock.quant']._get_available_quantity(
                production.product_id, location, lot_id=production.lot_producing_id), quantity)

    def _unit_mrb_case(self, decision='scrap'):
        production, checks, quarantine, stock = self._unit_order(second_check=True)
        board = self._stage_c_user('mrb-stock-%s' % production.id,
            ['quality.group_quality_manager', 'stock.group_stock_user', 'mrp.group_mrp_user',
             'quality_vataga.group_quality_production_executor'])
        second = self._stage_c_user('mrb-second-%s' % production.id,
                                   ['quality_vataga.group_quality_board_approval'])
        master = self._stage_c_user('mrb-master-%s' % production.id,
                                   ['quality_vataga.group_quality_production_master'])
        category = self.env['approval.category'].create({
            'name': 'AQC-C-TEST collective source scope', 'company_id': production.company_id.id,
            'approval_minimum': 2, 'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': user.id, 'required': True}) for user in (board, second)]})
        checks.team_id.write({'quality_mrb_category_id': category.id})
        checks[0].action_prepare_unit_labels()
        units = production.quality_unit_ids.sorted('suffix')
        self._unit_scan(checks[0], units, failed=units[3].ids)
        self._unit_scan(checks[1], units.sorted('suffix', reverse=True), failed=units[4].ids)
        checks.do_fail()
        alert = production.quality_production_case_ids.with_user(board)
        alert.write({'decision_type': decision, 'approval_user_id': board.id,
            'reason_id': self._stage_c_root_cause().id, 'production_master_id': master.id,
            'production_executor_id': board.id, 'production_assignment_reason': 'Isolated MRB test assignments',
            'decision_reason': 'Only two proven physical bad IDs, never the released three'})
        return production, checks, units, quarantine, stock, alert, board, second, master

    def test_unit_collective_mrb_preserves_three_and_scraps_only_two_or_requests_D(self):
        for decision in ('scrap', 'unbuild'):
            production, checks, units, quarantine, stock, alert, board, second, master = self._unit_mrb_case(decision)
            original_releases = production.quality_disposition_ids.release_move_ids.filtered(lambda move: move.state == 'done')
            alert.with_user(master).action_send_for_board_approval()
            request = alert.quality_mrb_request_id
            self.assertEqual(sum(item['quantity'] for item in request.quality_mrb_snapshot['stock']['production_residual_approval']), 2)
            self.assertIn(units[3].name, request.reason)
            self.assertIn(units[4].name, request.reason)
            self.assertNotIn(units[0].name, request.reason)
            request.with_user(board).action_approve()
            with self.assertRaises(UserError):
                alert.action_execute_board_quarantine()
            self.assertEqual(self.env['stock.quant']._get_available_quantity(
                production.product_id, stock, lot_id=production.lot_producing_id), 3)
            request.with_user(second).action_approve()
            self.assertEqual(alert.production_current_decision_id.actor_id, second)
            self.assertEqual(alert.production_current_decision_id.executor_id, board)
            alert.action_execute_board_quarantine()
            operations = alert.production_residual_operation_ids
            alert.action_execute_board_quarantine()
            self.assertEqual(alert.production_residual_operation_ids, operations)
            self.assertEqual(production.quality_disposition_ids.release_move_ids.filtered(lambda move: move.state == 'done'),
                             original_releases)
            self.assertEqual(set(checks.mapped('quality_state')), {'fail'})
            self.assertEqual(self.env['stock.quant']._get_available_quantity(
                production.product_id, stock, lot_id=production.lot_producing_id), 3)
            if decision == 'scrap':
                self.assertEqual(sum(operations.mapped('quantity')), 2)
                self.assertEqual(operations.scrap_id.location_id, quarantine)
                self.assertEqual(units[3:].mapped('state'), ['scrapped', 'scrapped'])
                self.assertFalse(units[:3].terminal_line_id)
                self.assertEqual(self.env['stock.quant']._get_available_quantity(
                    production.product_id, quarantine, lot_id=production.lot_producing_id), 0)
            else:
                self.assertTrue(alert.production_d_requested_at)
                self.assertFalse(operations)
                self.assertFalse(alert.board_unbuild_id)
                self.assertEqual(self.env['stock.quant']._get_available_quantity(
                    production.product_id, quarantine, lot_id=production.lot_producing_id), 2)

    def test_unit_collective_mrb_team_does_not_change_ordinary_authority(self):
        production, checks, units, quarantine, stock, alert, board, _second, master = self._unit_mrb_case()
        alert.with_user(master).action_confirm_ordinary_production()
        self.assertEqual(alert.production_route, 'ordinary')
        self.assertFalse(alert.quality_mrb_request_id)
        alert.action_execute_ordinary_production()
        self.assertEqual(sum(alert.production_residual_operation_ids.mapped('quantity')), 2)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=production.lot_producing_id), 3)
        self.assertEqual(set(checks.mapped('quality_state')), {'fail'})
        self.assertEqual(units[3:].mapped('state'), ['scrapped', 'scrapped'])

    def test_unit_c_scrap_retires_only_bad_two_preserving_good_three_and_qc(self):
        production, checks, quarantine, stock = self._unit_order(second_check=True)
        checks[0].action_prepare_unit_labels()
        units = production.quality_unit_ids.sorted('suffix')
        self._unit_scan(checks[0], units, failed=units[3].ids)
        self._unit_scan(checks[1], units.sorted('suffix', reverse=True), failed=units[4].ids)
        checks.do_fail()
        evidence = production.quality_production_case_ids.production_case_evidence
        self.assertEqual({row['current']['physical_unit']['value']
                          for facts in evidence.values() for row in facts['samples']}, set(units.ids))
        alert = self._stage_c_approve(production.quality_production_case_ids)
        alert.action_execute_board_quarantine()
        units.invalidate_recordset()
        self.assertEqual(units[:3].mapped('state'), ['active', 'active', 'active'])
        self.assertEqual(units[3:].mapped('state'), ['scrapped', 'scrapped'])
        self.assertFalse(units[:3].terminal_line_id)
        self.assertEqual(units[3:].terminal_line_id, alert.production_residual_operation_ids.scrap_id.move_ids.move_line_ids)
        self.assertTrue(production.lot_producing_id.exists())
        self.assertEqual(set(checks.mapped('quality_state')), {'fail'})
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=production.lot_producing_id), 3)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, quarantine, lot_id=production.lot_producing_id), 0)
        previous = alert.production_residual_operation_ids.scrap_id.move_ids
        alert.action_execute_board_quarantine()
        self.assertEqual(alert.production_residual_operation_ids.scrap_id.move_ids, previous)
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['report.quality_vataga.production_unit_labels']._get_report_values(units[3:].ids)

    def test_unit_setting_does_not_backfill_or_allow_rpc_activation(self):
        production, check, _q, _s = self._unit_order()
        production.product_id.quality_unit_identity_control = False
        new = self.env['mrp.production'].create({'product_id': production.product_id.id,
            'product_qty': 1, 'product_uom_id': production.product_uom_id.id,
            'picking_type_id': production.picking_type_id.id, 'quality_unit_identity_enabled': True})
        self.assertFalse(new.quality_unit_identity_enabled)
        production.product_id.quality_unit_identity_control = True
        self.assertFalse(new.quality_unit_identity_enabled)
        with self.assertRaises(AccessError), self.cr.savepoint():
            new.with_context(quality_vataga_unit_identity=True).write({'quality_unit_identity_enabled': True})
        self.assertFalse(check.sample_ids.unit_id)

    def test_unit_labels_qweb_contains_same_codes_without_creating_new_units(self):
        production, check, _q, _s = self._unit_order()
        check.action_prepare_unit_labels()
        units = production.quality_unit_ids
        before = units.mapped('code')
        for _attempt in range(2):
            units.action_print_labels()
            html, _kind = self.env['ir.actions.report']._render_qweb_html(
                'quality_vataga.production_unit_label_report', units.ids)
            self.assertIn(b'000595-001', html)
            self.assertIn(b'<img', html)
        self.assertEqual(production.quality_unit_ids.mapped('code'), before)

    def test_unit_native_barcode_handler_repeats_without_new_binding(self):
        production, check, _q, _s = self._unit_order(numeric=True)
        check.action_prepare_unit_labels()
        wizard = self.env['quality.production.unit.scan'].create({'check_id': check.id, 'quick_pass': True})
        code = production.quality_unit_ids[0].code
        wizard.on_barcode_scanned(code)
        first = check.sample_ids.filtered('unit_id')
        wizard.on_barcode_scanned(code)
        self.assertEqual(check.sample_ids.filtered('unit_id'), first)
        self.assertEqual(first.sample_result, 'pending')
        self.assertFalse(first.measurement_value_ids.has_numeric_value)
        self.assertIn(first.unit_id.name, wizard.last_result)

    def test_unit_standard_non_matrix_qc_can_keep_native_completion(self):
        production, _check, _q, _s = self._unit_order()
        native = self.env['quality.check'].create({'production_id': production.id,
            'product_id': production.product_id.id, 'company_id': production.company_id.id,
            'quality_state': 'pass'})
        self.assertFalse(native.quality_unit_identity_required)
        self.assertEqual(native.quality_state, 'pass')
        self.assertFalse(native.sample_ids.unit_id)

    def test_unit_stock_role_cannot_act_as_quality_inspector(self):
        production, check, _q, _s = self._unit_order()
        check.action_prepare_unit_labels()
        stock_user = self._stage_c_user('unit-stock-only-%s' % production.id, ['stock.group_stock_user'])
        self.assertEqual(production.quality_unit_ids[0].with_user(stock_user).name, '000595-001')
        with self.assertRaises(AccessError), self.cr.savepoint():
            check.with_user(stock_user).bind_production_unit(production.quality_unit_ids[0].code, quick_pass=True)
        self.assertFalse(check.sample_ids.unit_id)

    def test_unit_ordinary_separate_executor_retires_only_held_ids(self):
        production, check, _q, _s = self._unit_order()
        check.action_prepare_unit_labels()
        units = production.quality_unit_ids.sorted('suffix')
        self._unit_scan(check, units, failed=units[3:].ids)
        check.do_fail()
        alert = production.quality_production_case_ids
        coordinator = self._stage_c_user('unit-coordinator-%s' % production.id, ['quality.group_quality_manager'])
        master = self._stage_c_user('unit-master-%s' % production.id, ['quality_vataga.group_quality_production_master'])
        executor = self._stage_c_user('unit-executor-%s' % production.id,
                                     ['quality_vataga.group_quality_production_executor', 'stock.group_stock_user'])
        alert.with_user(coordinator).write({'production_master_id': master.id, 'production_executor_id': executor.id,
                                           'production_assignment_reason': 'Physical unit ordinary test'})
        alert.with_user(master).write({'decision_type': 'scrap', 'decision_reason': 'Two held labelled items',
                                       'reason_id': self._stage_c_root_cause().id})
        alert.with_user(master).action_confirm_ordinary_production()
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(master).action_execute_ordinary_production()
        alert.with_user(executor).action_execute_ordinary_production()
        units.invalidate_recordset()
        self.assertEqual(units[:3].mapped('state'), ['active', 'active', 'active'])
        self.assertEqual(units[3:].mapped('state'), ['scrapped', 'scrapped'])
        previous = alert.production_residual_operation_ids
        alert.with_user(executor).action_execute_ordinary_production()
        self.assertEqual(alert.production_residual_operation_ids, previous)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.category = cls.env['maintenance.equipment.category'].create({
            'name': 'Мультиметри (тест)',
        })
        cls.alternative_category = cls.env[
            'maintenance.equipment.category'
        ].create({
            'name': 'Струмовимірювальні кліщі (тест)',
        })
        cls.other_category = cls.env[
            'maintenance.equipment.category'
        ].create({
            'name': 'Інша категорія (тест)',
        })
        cls.no_equipment_category = cls.env[
            'maintenance.equipment.category'
        ].create({
            'name': 'Самостійна перевірка (тест)',
            'requires_equipment_selection': False,
        })
        cls.numeric_parameter = cls.env[
            'quality.equipment.parameter'
        ].create({
            'name': 'Напруга',
            'parameter_type': 'numeric',
            'unit': 'В',
        })
        cls.boolean_parameter = cls.env[
            'quality.equipment.parameter'
        ].create({
            'name': 'Цілісність кола',
            'parameter_type': 'boolean',
        })
        cls.string_parameter = cls.env[
            'quality.equipment.parameter'
        ].create({
            'name': 'Індикація',
            'parameter_type': 'string',
        })
        cls.category.applicable_parameter_ids = [Command.set([
            cls.numeric_parameter.id,
            cls.boolean_parameter.id,
            cls.string_parameter.id,
        ])]
        cls.alternative_category.applicable_parameter_ids = [
            Command.set([
                cls.numeric_parameter.id,
                cls.boolean_parameter.id,
                cls.string_parameter.id,
            ]),
        ]
        cls.no_equipment_category.applicable_parameter_ids = [
            Command.set([
                cls.numeric_parameter.id,
                cls.boolean_parameter.id,
                cls.string_parameter.id,
            ]),
        ]

        cls.equipment = cls.env['maintenance.equipment'].create({
            'name': 'Цифровий мультиметр',
            'category_id': cls.category.id,
            'serial_no': 'DMM-0002',
        })
        cls.second_equipment = cls.env['maintenance.equipment'].create({
            'name': 'Резервний мультиметр',
            'category_id': cls.category.id,
            'serial_no': 'DMM-0003',
        })
        cls.alternative_equipment = cls.env[
            'maintenance.equipment'
        ].create({
            'name': 'Струмовимірювальні кліщі',
            'category_id': cls.alternative_category.id,
            'serial_no': 'CLAMP-0002',
        })
        cls.other_equipment = cls.env['maintenance.equipment'].create({
            'name': 'Інше обладнання',
            'category_id': cls.other_category.id,
            'serial_no': 'OTHER-1',
        })
        cls.no_equipment_category_equipment = cls.env[
            'maintenance.equipment'
        ].create({
            'name': 'Технічний запис самостійної перевірки',
            'category_id': cls.no_equipment_category.id,
            'serial_no': 'NO-EQUIPMENT-1',
        })

        cls.quality_team = cls.env[
            'quality.alert.team'
        ].search([], limit=1)
        if not cls.quality_team:
            cls.quality_team = cls.env['quality.alert.team'].create({
                'name': 'Тестова команда якості матриці',
            })
        cls.test_type = cls.env[
            'quality.point.test_type'
        ].search([], limit=1)
        if not cls.test_type:
            cls.test_type = cls.env['quality.point.test_type'].create({
                'name': 'Тестовий тип матриці',
                'technical_name': 'quality_vataga_matrix_test',
            })
        cls.picking_type = cls.env[
            'stock.picking.type'
        ].search([], limit=1)
        cls.quality_point = cls.env['quality.point'].create({
            'title': 'Тестовий QCP матриці',
            'team_id': cls.quality_team.id,
            'test_type_id': cls.test_type.id,
            'picking_type_ids': [Command.set(cls.picking_type.ids)],
        })
        allowed_category_ids = [
            cls.category.id,
            cls.alternative_category.id,
        ]
        cls.numeric_line = cls.env[
            'quality.control.parameter.line'
        ].create({
            'quality_point_id': cls.quality_point.id,
            'sequence': 10,
            'control_type': 'instrumental',
            'equipment_category_ids': [
                Command.set(allowed_category_ids),
            ],
            'parameter_id': cls.numeric_parameter.id,
            'min_tolerance_input': '0',
            'max_tolerance_input': '10',
        })
        cls.boolean_line = cls.env[
            'quality.control.parameter.line'
        ].create({
            'quality_point_id': cls.quality_point.id,
            'sequence': 20,
            'control_type': 'functional',
            'equipment_category_ids': [
                Command.set(allowed_category_ids),
            ],
            'parameter_id': cls.boolean_parameter.id,
            'text_norm': 'Так',
        })
        cls.string_line = cls.env[
            'quality.control.parameter.line'
        ].create({
            'quality_point_id': cls.quality_point.id,
            'sequence': 30,
            'control_type': 'functional',
            'equipment_category_ids': [
                Command.set(allowed_category_ids),
            ],
            'parameter_id': cls.string_parameter.id,
            'text_norm': 'Працює коректно',
        })

    def _create_check(self):
        return self._create_check_for_point(self.quality_point)

    def test_alert_description_contains_only_failures_and_escapes_html(self):
        check = self._create_check()
        sample = self._add_sample(check)
        check.update_measurement_visual_result(sample.id, 'no')
        numeric = sample.measurement_value_ids.filtered(lambda value: value.parameter_type == 'numeric')
        boolean = sample.measurement_value_ids.filtered(lambda value: value.parameter_type == 'boolean')
        text = sample.measurement_value_ids.filtered(lambda value: value.parameter_type == 'string')
        check.update_measurement_value(numeric.id, {'numeric_input': '11'})
        check.update_measurement_value(boolean.id, {'boolean_value': 'yes'})
        check.update_measurement_value(text.id, {
            'string_value': '<script>alert(1)</script>', 'manual_result': 'fail',
        })
        description = str(check._get_technical_board_failure_description())
        self.assertIn(numeric.column_id.parameter_name, description)
        self.assertIn(numeric.failure_reason, description)
        self.assertIn('візуальний контроль', description)
        self.assertIn('11', description)
        self.assertNotIn(boolean.column_id.parameter_name, description)
        self.assertNotIn('<script>', description)
        self.assertIn('&lt;script&gt;', description)
        self.assertEqual(check.quality_state, 'none')

        check.do_fail()
        alerts = self.env['quality.alert'].create([
            {'check_id': check.id, 'team_id': self.quality_team.id,
             'description': '<p>Existing inspector note</p>'},
            {'check_id': check.id, 'team_id': self.quality_team.id},
            {'team_id': self.quality_team.id, 'description': '<p>Unrelated alert</p>'},
        ])
        for alert in alerts[:2]:
            self.assertIn(numeric.column_id.parameter_name, alert.description)
            self.assertIn(numeric.failure_reason, alert.description)
            self.assertIn('візуальний контроль', alert.description)
            self.assertNotIn('<script>', alert.description)
        self.assertIn('Existing inspector note', alerts[0].description)
        self.assertIn('Unrelated alert', alerts[2].description)
        self.assertNotIn('Виявлені невідповідності', alerts[2].description)

    def test_failed_alert_creation_does_not_require_write(self):
        point = self._create_visual_only_point('Create-only alert check')
        check = self._create_check_for_point(point)
        sample = self._add_sample(check)
        check.update_measurement_visual_result(sample.id, 'no')
        check.do_fail()
        user = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Create-only Quality inspector',
            'login': 'quality_board_create_only',
            'groups_id': [Command.set(self.env.ref('quality.group_quality_user').ids)],
            'company_id': self.env.company.id,
            'company_ids': [Command.set(self.env.company.ids)],
        })
        self.env['ir.rule'].create({
            'name': 'Test deny alert writes',
            'model_id': self.env['ir.model']._get_id('quality.alert'),
            'domain_force': "[('id', '=', 0)]",
            'perm_read': False, 'perm_create': False,
            'perm_write': True, 'perm_unlink': False,
        })
        alert = self.env['quality.alert'].with_user(user).create({
            'check_id': check.id, 'team_id': self.quality_team.id,
            'description': '<p>Original note</p>',
        })
        self.assertIn('Original note', alert.description)
        self.assertIn('візуальний контроль', alert.description)

    def test_alert_description_uses_default_check_and_preserves_default_text(self):
        point = self._create_visual_only_point('Alert description visual check')
        check = self._create_check_for_point(point)
        sample = self._add_sample(check)
        check.update_measurement_visual_result(sample.id, 'no')
        check.do_fail()
        alert = self.env['quality.alert'].with_context(
            default_check_id=check.id,
            default_description='<p>Action default note</p>',
        ).create({'team_id': self.quality_team.id})
        self.assertEqual(alert.check_id, check)
        self.assertIn('Action default note', alert.description)
        self.assertIn('візуальний контроль', alert.description)

    def test_alert_without_failed_check_preserves_description(self):
        check = self._create_check()
        for values in ({}, {'check_id': check.id}):
            alert = self.env['quality.alert'].create(dict(
                values, team_id=self.quality_team.id,
                description='<p>Existing note</p>',
            ))
            self.assertIn('Existing note', alert.description)
            self.assertNotIn('Виявлені невідповідності', alert.description)

    def test_alert_description_empty_for_pending_and_passed_values(self):
        check = self._create_check()
        self.assertFalse(check._get_technical_board_failure_description())
        sample = self._add_sample(check)
        check.update_measurement_visual_result(sample.id, 'yes')
        self.assertFalse(check._get_technical_board_failure_description())

    def _create_check_for_point(self, point, **values):
        return self.env['quality.check'].create({
            'point_id': point.id,
            'team_id': point.team_id.id,
            'test_type_id': point.test_type_id.id,
            **values,
        })

    def _add_sample(self, check):
        check.add_measurement_samples(1)
        return check.sample_ids

    def _create_quality_point(self, title):
        return self.env['quality.point'].create({
            'title': title,
            'team_id': self.quality_team.id,
            'test_type_id': self.test_type.id,
            'picking_type_ids': [Command.set(self.picking_type.ids)],
        })

    def _create_visual_only_point(self, title, required=True):
        point = self._create_quality_point(title)
        point.visual_sample_control_required = required
        return point

    def _create_boolean_point(self, title, categories):
        point = self._create_quality_point(title)
        line = self.env['quality.control.parameter.line'].create({
            'quality_point_id': point.id,
            'sequence': 10,
            'control_type': 'functional',
            'equipment_category_ids': [
                Command.set(categories.ids),
            ],
            'parameter_id': self.boolean_parameter.id,
            'text_norm': 'Так',
        })
        return point, line

    def _run_post_migration(self, migration_version, previous_version):
        migration_path = os.path.join(
            get_module_path('quality_vataga'),
            'migrations',
            migration_version,
            'post-migration.py',
        )
        migration = runpy.run_path(migration_path)
        migration['migrate'](self.cr, previous_version)

    def test_new_check_matrix_data_uses_false_id(self):
        new_check = self.env['quality.check'].new({})

        self.assertEqual(
            new_check.measurement_matrix_data,
            {'quality_check_id': False},
        )

    def _create_matrix_production(self, planned_quantity, bom=None):
        product = bom.product_id if bom else self.env['product.product'].create({
            'name': 'Виріб для автоматичної вибірки',
            'type': 'consu',
        })
        picking_type = self.env['stock.warehouse'].search([
            ('company_id', '=', self.env.company.id),
            ('manu_type_id.quality_quarantine_location_id', '=', False),
        ], limit=1).manu_type_id
        production = self.env['mrp.production'].create({
            'product_id': product.id,
            'product_uom_id': product.uom_id.id,
            'product_qty': planned_quantity,
            'picking_type_id': picking_type.id,
            'bom_id': bom.id if bom else False,
        })
        production.action_confirm()
        return production

    def _create_lot_matrix_production(self, planned_quantity=5):
        product = self.env['product.product'].create({
            'name': 'Виріб з партійним обліком',
            'type': 'product',
            'tracking': 'lot',
        })
        workcenter = self.env['mrp.workcenter'].create({
            'name': 'Дільниця міжопераційного контролю',
        })
        bom = self.env['mrp.bom'].create({
            'product_id': product.id,
            'product_tmpl_id': product.product_tmpl_id.id,
            'operation_ids': [
                Command.create({
                    'name': name,
                    'sequence': sequence,
                    'workcenter_id': workcenter.id,
                })
                for sequence, name in [(10, 'Виготовлення'), (20, 'Контроль')]
            ],
        })
        return self._create_matrix_production(planned_quantity=planned_quantity, bom=bom)

    def test_control_stage_is_copied_from_point_at_creation(self):
        point = self.quality_point
        incoming = self._create_check()
        point.x_control_stage = 'in_process'
        in_process = self._create_check_for_point(
            point, x_control_stage='incoming',
        )
        point.x_control_stage = 'final'
        final = self._create_check()

        self.assertEqual(incoming.x_control_stage, 'incoming')
        self.assertEqual(in_process.x_control_stage, 'in_process')
        self.assertEqual(final.x_control_stage, 'final')
        with self.assertRaises(UserError):
            in_process.write({'x_control_stage': 'incoming'})
        for check in incoming | final:
            self.assertTrue(check.add_measurement_samples(2)['manual_samples'])
            self.assertEqual(len(check.sample_ids), 2)
            check.remove_measurement_samples(1)
            self.assertEqual(len(check.sample_ids), 1)

    def test_in_process_samples_use_actual_quantity_and_keep_results(self):
        production = self._create_matrix_production(planned_quantity=5)
        production.qty_producing = 5
        finished_move = production.move_finished_ids
        finished_move.write({'quantity': 5, 'picked': False})
        self.quality_point.x_control_stage = 'in_process'
        check = self._create_check_for_point(
            self.quality_point, production_id=production.id,
        )
        data = check.get_measurement_matrix_data()
        self.assertFalse(data['samples'])
        self.assertFalse(data['manual_samples'])
        self.assertIn('ще не зареєстровано', data['automatic_sample_message'])
        with self.assertRaises(ValidationError):
            check.do_pass()

        production.qty_producing = 3
        finished_move.write({'quantity': 3, 'picked': True})
        picked_line = finished_move.move_line_ids.filtered('picked')
        picked_line.copy({
            'move_id': finished_move.id, 'quantity': 2, 'picked': False,
        })
        self.assertEqual(production.product_qty, 5)
        self.assertEqual(finished_move.quantity, 5)
        data = check.get_measurement_matrix_data()
        self.assertEqual(
            [sample['sample_number'] for sample in data['samples']], [1, 2, 3],
        )
        self.assertFalse(data['automatic_sample_message'])
        with self.assertRaises(UserError):
            check.add_measurement_samples(1)
        with self.assertRaises(UserError):
            check.remove_measurement_samples(1)
        with self.assertRaises(UserError):
            check.sample_ids[-1:].sudo().unlink()
        with self.assertRaises(UserError):
            self.env['quality.check.sample'].sudo().with_context(
                quality_vataga_sample_initialization=True,
            ).create({'quality_check_id': check.id, 'sample_number': 4})

        samples = check.sample_ids
        first_value = samples[0].measurement_value_ids.filtered(
            lambda value: value.parameter_type == 'numeric',
        )
        check.update_measurement_value(first_value.id, {'numeric_input': '7'})
        picked_line.quantity = 2
        reopened = check.get_measurement_matrix_data()
        self.assertEqual([sample['id'] for sample in reopened['samples']], samples.ids)
        self.assertEqual(check.sample_ids, samples)
        self.assertEqual(first_value.numeric_value, 7)

        with self.assertRaisesRegex(ValidationError, 'Оберіть'):
            check.do_pass()
        check.equipment_selection_ids.with_context(
            quality_vataga_equipment_selection=True,
        ).write({'equipment_ids': [Command.set(self.equipment.ids)]})
        with self.assertRaisesRegex(ValidationError, 'Заповніть'):
            check.write({'quality_state': 'pass'})
        values = {
            'numeric': {'numeric_input': '7'},
            'boolean': {'boolean_value': 'yes'},
            'string': {'string_value': 'Справно', 'manual_result': 'pass'},
        }
        for sample in samples:
            for value in sample.measurement_value_ids:
                check.update_measurement_value(value.id, values[value.parameter_type])
        with self.assertRaisesRegex(ValidationError, 'Заповніть візуальний'):
            check.do_pass()
        for sample in samples:
            check.update_measurement_visual_result(sample.id, 'yes')
        check.do_pass()
        self.assertEqual(check.quality_state, 'pass')
        self.assertEqual(check.sample_ids, samples)

    def test_in_process_check_can_be_opened_after_production_completion(self):
        production = self._create_matrix_production(planned_quantity=3)
        point = self._create_visual_only_point('Автовибірка після випуску')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(point, production_id=production.id)
        production.qty_producing = 3
        production.move_finished_ids.write({'quantity': 3, 'picked': True})
        check.get_measurement_matrix_data()
        for sample in check.sample_ids:
            check.update_measurement_visual_result(sample.id, 'yes')
        check.do_pass()
        sample_ids = check.sample_ids.ids
        production.with_context(skip_backorder=True).button_mark_done()

        self.assertEqual(production.state, 'done')
        reopened = check.get_measurement_matrix_data()
        self.assertEqual([sample['id'] for sample in reopened['samples']], sample_ids)
        self.assertFalse(reopened['editable'])
        check_after = self._create_check_for_point(point, production_id=production.id)
        self.assertEqual(len(check_after.get_measurement_matrix_data()['samples']), 3)

    def test_in_process_reads_confirmed_enterprise_registration(self):
        checks = self.env['quality.check']
        if 'finished_product_sequence' not in checks._fields:
            self.skipTest('Shop Floor is not installed')
        register_type = self.env['quality.point.test_type'].search([
            ('technical_name', '=', 'register_production'),
        ], limit=1)
        self.assertTrue(register_type)
        production = self._create_matrix_production(planned_quantity=5)
        workorder = self.env['mrp.workorder'].create({
            'name': 'Контроль операції',
            'production_id': production.id,
            'workcenter_id': self.env['mrp.workcenter'].create({
                'name': 'Дільниця автоматичної вибірки',
            }).id,
            'product_uom_id': production.product_uom_id.id,
        })
        point = self._create_visual_only_point('Міжопераційний контроль')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(
            point, production_id=production.id, workorder_id=workorder.id,
        )
        registration = checks.create({
            'production_id': production.id,
            'workorder_id': workorder.id,
            'product_id': production.product_id.id,
            'team_id': point.team_id.id,
            'test_type_id': register_type.id,
            'qty_done': 3,
        })
        self.assertFalse(check.get_measurement_matrix_data()['samples'])

        registration.action_next()
        self.assertEqual(registration.quality_state, 'pass')
        self.assertEqual(production.product_qty, 5)
        self.assertEqual(production.qty_produced, 0)
        self.assertEqual(len(check.get_measurement_matrix_data()['samples']), 3)

    def test_in_process_reads_previous_workorder_registration_for_same_lot(self):
        checks = self.env['quality.check']
        if 'finished_product_sequence' not in checks._fields:
            self.skipTest('Shop Floor is not installed')
        register_type = self.env['quality.point.test_type'].search([
            ('technical_name', '=', 'register_production'),
        ], limit=1)
        self.assertTrue(register_type)
        production = self._create_lot_matrix_production()
        product = production.product_id
        first, second = production.workorder_ids.sorted(
            lambda workorder: workorder.operation_id.sequence,
        )
        self.assertEqual(second.blocked_by_workorder_ids, first)
        lot, other_lot = self.env['stock.lot'].create([
            {'name': name, 'product_id': product.id, 'company_id': production.company_id.id}
            for name in ['Партія контролю', 'Інша партія']
        ])
        point = self._create_visual_only_point('Контроль після виготовлення')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(
            point, production_id=production.id, workorder_id=second.id,
        )
        registration_vals = {
            'production_id': production.id,
            'workorder_id': first.id,
            'product_id': product.id,
            'team_id': point.team_id.id,
            'test_type_id': register_type.id,
        }
        checks.create(dict(
            registration_vals, lot_id=other_lot.id, qty_done=4,
        )).action_next()
        checks.create(dict(
            registration_vals, lot_id=lot.id, qty_done=2,
            finished_product_sequence=1,
        )).action_next()
        registration = checks.create(dict(
            registration_vals, lot_id=lot.id, qty_done=3,
        ))
        first.button_start(bypass=True)
        production.qty_producing = 3
        self.assertFalse(check.lot_id)
        self.assertEqual(production.lot_producing_id, lot)
        self.assertFalse(check.get_measurement_matrix_data()['samples'])

        registration.action_next()
        self.assertEqual(registration.quality_state, 'pass')
        self.assertEqual(production.product_qty, 5)
        self.assertEqual(production.qty_producing, 3)
        self.assertEqual(production.qty_produced, 0)
        data = check.get_measurement_matrix_data()
        self.assertEqual([row['sample_number'] for row in data['samples']], [1, 2, 3])
        sample_ids = check.sample_ids.ids
        check.update_measurement_visual_result(sample_ids[0], 'yes')
        reopened = check.get_measurement_matrix_data()['samples']
        self.assertEqual([row['id'] for row in reopened], sample_ids)
        self.assertEqual(reopened[0]['visual_result'], 'yes')

    def test_registered_lot_before_first_start_does_not_ask_to_record_twice(self):
        production = self._create_lot_matrix_production()
        point = self._create_visual_only_point('ВТК перед стартом')
        point.x_control_stage = 'in_process'
        first = production.workorder_ids.sorted(lambda wo: wo.operation_id.sequence)[0]
        check = self._create_check_for_point(point, production_id=production.id, workorder_id=first.id)
        lot = self.env['stock.lot'].create({
            'name': 'QA-READY-MATRIX', 'product_id': production.product_id.id,
            'company_id': production.company_id.id,
        })
        production.write({'qty_producing': 1, 'lot_producing_id': lot.id})
        production.set_qty_producing()
        self.assertEqual(production.quality_registered_quantity, 1)
        self.assertEqual(production.quality_registered_lot_id, lot)
        self.assertEqual(production.state, 'confirmed')
        data = check.get_measurement_matrix_data()
        self.assertFalse(data['samples'])
        self.assertIn('Розпочніть робочу операцію', data['automatic_sample_message'])

    def test_shop_floor_dialog_builds_next_operation_matrix_before_stock_posting(self):
        checks = self.env['quality.check']
        if 'finished_product_sequence' not in checks._fields:
            self.skipTest('Shop Floor is not installed')
        production = self._create_lot_matrix_production()
        first, second = production.workorder_ids.sorted(
            lambda workorder: workorder.operation_id.sequence,
        )
        lot = self.env['stock.lot'].create({
            'name': 'Партія з діалогу Shop Floor',
            'product_id': production.product_id.id,
            'company_id': production.company_id.id,
        })
        point = self._create_visual_only_point('Контроль на наступній операції')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(
            point, production_id=production.id, workorder_id=second.id,
        )
        first.button_start(bypass=True)
        self.assertEqual(first.state, 'progress')
        self.assertEqual(second.state, 'pending')
        self.assertEqual(production.qty_producing, 5)
        production.lot_producing_id = lot
        self.assertFalse(check.get_measurement_matrix_data()['samples'])

        # The built-in dialog saves the MO and calls this RPC.
        production.write({'qty_producing': 3, 'lot_producing_id': lot.id})
        production.set_qty_producing()
        self.assertFalse(check.lot_id)
        self.assertEqual(production.product_qty, 5)
        self.assertEqual(production.qty_produced, 0)
        self.assertEqual(first.qty_producing, 3)
        self.assertEqual(second.qty_producing, 3)
        self.assertFalse(checks.search_count([
            ('production_id', '=', production.id),
            ('test_type_id.technical_name', '=', 'register_production'),
        ]))
        data = check.get_measurement_matrix_data()
        self.assertEqual([row['sample_number'] for row in data['samples']], [1, 2, 3])
        sample_ids = check.sample_ids.ids
        for sample_id in sample_ids:
            check.update_measurement_visual_result(sample_id, 'yes')
        check.do_pass()
        production.with_context(skip_backorder=True).button_mark_done()

        self.assertEqual(production.state, 'done')
        self.assertEqual(production.qty_produced, 3)
        reopened = check.get_measurement_matrix_data()['samples']
        self.assertEqual([row['id'] for row in reopened], sample_ids)
        self.assertEqual([row['visual_result'] for row in reopened], ['yes'] * 3)
        check_after = self._create_check_for_point(
            point, production_id=production.id, workorder_id=second.id,
        )
        self.assertEqual(len(check_after.get_measurement_matrix_data()['samples']), 3)

    def test_shop_floor_full_batch_requires_confirmation_before_stock_posting(self):
        if 'finished_product_sequence' not in self.env['quality.check']._fields:
            self.skipTest('Shop Floor is not installed')
        production = self._create_lot_matrix_production(planned_quantity=2)
        first, second = production.workorder_ids.sorted(
            lambda workorder: workorder.operation_id.sequence,
        )
        lot, other_lot = self.env['stock.lot'].create([
            {
                'name': name,
                'product_id': production.product_id.id,
                'company_id': production.company_id.id,
            }
            for name in ('Підтверджена партія', 'Інша партія')
        ])
        point = self._create_visual_only_point('Міжопераційний контроль повної партії')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(
            point, production_id=production.id, workorder_id=second.id,
        )
        first.button_start(bypass=True)
        production.write({'qty_producing': 2, 'lot_producing_id': lot.id})
        self.assertFalse(check.get_measurement_matrix_data()['samples'])

        production.set_qty_producing()
        self.assertEqual(check._get_in_process_sample_quantity(), (2, False))
        production.lot_producing_id = other_lot
        self.assertFalse(check.get_measurement_matrix_data()['samples'])
        production.lot_producing_id = lot
        self.assertFalse(check.get_measurement_matrix_data()['samples'])

        production.set_qty_producing()
        self.assertEqual(production.qty_produced, 0)
        samples = check.get_measurement_matrix_data()['samples']
        self.assertEqual([row['sample_number'] for row in samples], [1, 2])
        self.assertEqual(check.get_measurement_matrix_data()['samples'], samples)

    def test_shop_floor_confirms_full_batch_for_check_without_operation(self):
        production = self._create_lot_matrix_production(planned_quantity=4)
        first = production.workorder_ids.sorted('sequence')[:1]
        self.assertTrue(first)
        first.button_start(bypass=True)
        lot, other_lot = self.env['stock.lot'].create([
            {
                'name': name,
                'product_id': production.product_id.id,
                'company_id': production.company_id.id,
            }
            for name in ('Підтверджена партія MO', 'Інша партія MO')
        ])
        production.write({'qty_producing': 4, 'lot_producing_id': lot.id})
        point = self._create_visual_only_point('Міжопераційний контроль на рівні MO')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(point, production_id=production.id)
        wrong_lot_check = self._create_check_for_point(
            point, production_id=production.id, lot_id=other_lot.id,
        )
        self.assertFalse(check.workorder_id)
        self.assertFalse(check.get_measurement_matrix_data()['samples'])

        production.set_qty_producing()
        self.assertEqual(production.quality_registered_quantity, 4)
        self.assertEqual(production.quality_registered_lot_id, lot)
        self.assertEqual(production.qty_produced, 0)
        self.assertFalse(wrong_lot_check.get_measurement_matrix_data()['samples'])
        samples = check.get_measurement_matrix_data()['samples']
        self.assertEqual([row['sample_number'] for row in samples], [1, 2, 3, 4])
        self.assertEqual(check.automatic_sample_lot_id, lot)
        self.assertEqual(check.get_measurement_matrix_data()['samples'], samples)

    def test_shop_floor_registers_partial_batch_before_last_operation(self):
        production = self._create_lot_matrix_production(planned_quantity=5)
        first, last = production.workorder_ids.sorted('sequence')
        lot, other_lot = self.env['stock.lot'].create([
            {
                'name': name,
                'product_id': production.product_id.id,
                'company_id': production.company_id.id,
            }
            for name in ('Партія часткового випуску', 'Змінена партія')
        ])
        point = self._create_visual_only_point('Контроль часткового випуску на рівні MO')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(point, production_id=production.id)
        production.write({'qty_producing': 3, 'lot_producing_id': lot.id})
        first.with_context(no_start_next=True, mrp_display=True).do_finish()
        self.assertEqual(first.state, 'done')
        self.assertTrue(production.quality_shop_floor_registration_required)
        self.assertFalse(check.get_measurement_matrix_data()['samples'])

        production.set_qty_producing()
        self.assertFalse(production.quality_shop_floor_registration_required)
        production.qty_producing = 2
        self.assertTrue(production.quality_shop_floor_registration_required)
        production.qty_producing = 3
        production.set_qty_producing()
        production.lot_producing_id = other_lot
        self.assertTrue(production.quality_shop_floor_registration_required)
        self.assertFalse(check.get_measurement_matrix_data()['samples'])

        production.lot_producing_id = lot
        production.set_qty_producing()
        last.with_context(no_start_next=True, mrp_display=True).do_finish()
        self.assertEqual(last.state, 'done')
        self.assertEqual(production.qty_produced, 0)
        self.assertFalse(production.quality_shop_floor_registration_required)
        samples = check.get_measurement_matrix_data()['samples']
        self.assertEqual([row['sample_number'] for row in samples], [1, 2, 3])
        self.assertEqual(check.automatic_sample_lot_id, lot)
        self.assertEqual(check.get_measurement_matrix_data()['samples'], samples)

    def test_shop_floor_confirms_full_batch_without_workorders(self):
        production = self._create_matrix_production(planned_quantity=4)
        point = self._create_visual_only_point('Міжопераційний контроль без операцій')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(point, production_id=production.id)
        production.qty_producing = 4
        self.assertFalse(production.workorder_ids)
        self.assertFalse(check.get_measurement_matrix_data()['samples'])

        production.set_qty_producing()
        self.assertEqual(production.quality_registered_quantity, 4)
        self.assertEqual(production.qty_produced, 0)
        create_samples = type(check)._create_measurement_samples

        def check_snapshot_is_flushed(record, *args):
            record.env.cr.execute(
                'SELECT automatic_sample_count FROM quality_check WHERE id = %s',
                [record.id],
            )
            self.assertEqual(record.env.cr.fetchone()[0], 4)
            return create_samples(record, *args)

        with patch.object(type(check), '_create_measurement_samples', check_snapshot_is_flushed):
            samples = check.get_measurement_matrix_data()['samples']
        self.assertEqual([row['sample_number'] for row in samples], [1, 2, 3, 4])
        self.assertEqual(check.get_measurement_matrix_data()['samples'], samples)

    def test_point_without_matrix_configuration_stays_standard(self):
        point = self._create_visual_only_point(
            'Стандартна перевірка без custom matrix',
            required=False,
        )
        check = self._create_check_for_point(point)

        self.assertFalse(check.measurement_matrix_required)
        self.assertFalse(check.measurement_column_ids)
        self.assertFalse(check.equipment_selection_ids)
        self.assertFalse(check.sample_ids)
        self.assertFalse(check.can_initialize_measurement_matrix)
        check._validate_measurement_can_pass()
        with self.assertRaisesRegex(
            UserError,
            'матриця показників не потрібна',
        ):
            check.add_measurement_samples(1)

    def test_visual_only_check_has_matrix_without_dynamic_structure(self):
        point = self._create_visual_only_point(
            'Візуальна перевірка без показників',
        )
        check = self._create_check_for_point(point)

        self.assertTrue(check.measurement_matrix_required)
        self.assertFalse(check.measurement_column_ids)
        self.assertFalse(check.equipment_selection_ids)
        self.assertFalse(check.sample_ids)
        self.assertFalse(check.can_initialize_measurement_matrix)
        self.assertEqual(check.get_measurement_matrix_data()['columns'], [])
        with self.assertRaisesRegex(UserError, 'незмінним snapshot'):
            check.write({'measurement_matrix_required': False})

    def test_visual_only_samples_are_created_without_measurement_values(self):
        point = self._create_visual_only_point(
            'Кілька зразків візуального контролю',
        )
        check = self._create_check_for_point(point)

        matrix_data = check.add_measurement_samples(3)

        self.assertEqual(check.sample_ids.mapped('sample_number'), [1, 2, 3])
        self.assertFalse(check.sample_ids.measurement_value_ids)
        self.assertEqual(len(matrix_data['samples']), 3)
        self.assertEqual(
            set(check.sample_ids.mapped('sample_result')),
            {'pending'},
        )
        self.assertFalse(check.measurement_matrix_complete)
        self.assertTrue(check.equipment_selection_complete)

    def test_visual_only_empty_result_blocks_pass_and_yes_allows_it(self):
        point = self._create_visual_only_point(
            'Успішний візуальний контроль',
        )
        check = self._create_check_for_point(point)
        sample = self._add_sample(check)

        self.assertEqual(sample.sample_result, 'pending')
        self.assertFalse(sample.is_complete)
        self.assertFalse(sample.has_failure)
        with self.assertRaisesRegex(
            ValidationError,
            'Заповніть візуальний контроль для всіх зразків',
        ):
            check.do_pass()

        check.update_measurement_visual_result(sample.id, 'yes')

        self.assertEqual(sample.sample_result, 'pass')
        self.assertTrue(sample.is_complete)
        self.assertFalse(sample.has_failure)
        self.assertTrue(check.measurement_matrix_complete)
        self.assertTrue(check.can_pass_measurement_check)
        check.do_pass()
        self.assertEqual(check.quality_state, 'pass')

    def _create_quarantine_order(self, *, with_check=True, controlled=True):
        warehouse_count = self.env['stock.warehouse'].search_count([
            ('code', '=like', 'Q13%'),
        ])
        warehouse = self.env['stock.warehouse'].create({
            'name': f'Склад перевірки карантину {warehouse_count}',
            'code': f'Q13{warehouse_count:02d}',
        })
        quarantine = self.env['stock.location'].with_context(
            **{QUARANTINE_CONTEXT: QUARANTINE_OPERATION},
        ).create({
            'name': 'Очікує перевірку якості', 'usage': 'internal',
            'location_id': warehouse.view_location_id.id,
            'company_id': warehouse.company_id.id, 'quality_quarantine': True,
        })
        picking_type = warehouse.manu_type_id
        picking_type.with_context(**{QUARANTINE_CONTEXT: QUARANTINE_OPERATION}).write({
            'quality_quarantine_location_id': quarantine.id,
        })
        product = self.env['product.product'].create({
            'name': 'Партія для перевірки карантину', 'type': 'product', 'tracking': 'lot',
        })
        workcenter = self.env['mrp.workcenter'].create({'name': 'Контроль партії'})
        bom = self.env['mrp.bom'].create({
            'product_id': product.id,
            'product_tmpl_id': product.product_tmpl_id.id,
            'operation_ids': [Command.create({'name': 'Контроль', 'workcenter_id': workcenter.id})],
        })
        point = self.env['quality.point']
        if controlled:
            point = point.create({
                'title': 'Обов’язковий міжопераційний контроль',
                'team_id': self.quality_team.id,
                'test_type_id': self.env['quality.point.test_type'].search([
                    ('technical_name', '=', 'passfail'),
                ], limit=1).id,
                'picking_type_ids': [Command.set(picking_type.ids)],
                'operation_id': bom.operation_ids.id,
                'product_ids': [Command.set(product.ids)],
                'x_control_stage': 'in_process',
                'visual_sample_control_required': True,
            })
        production = self.env['mrp.production'].create({
            'product_id': product.id, 'product_qty': 5, 'product_uom_id': product.uom_id.id,
            'picking_type_id': picking_type.id, 'bom_id': bom.id,
        })
        production.action_confirm()
        check = production.quality_quarantine_check_ids.filtered(lambda rec: rec.point_id == point)
        if with_check and controlled and not check:
            check = self._create_check_for_point(
                point, production_id=production.id, workorder_id=production.workorder_ids.id,
                product_id=product.id, company_id=production.company_id.id,
            )
        if not with_check:
            check.unlink()
            check = self.env['quality.check']
        lot = self.env['stock.lot'].create({
            'name': 'Тестова партія', 'product_id': product.id, 'company_id': production.company_id.id,
        })
        production.write({'lot_producing_id': lot.id, 'qty_producing': 5})
        return production, check, quarantine, warehouse.lot_stock_id

    def test_no_quarantine_blocks_pending_and_failed_but_not_passing_matrix(self):
        for result in ('pending', 'fail', 'pass'):
            with self.subTest(result=result):
                production, check, _, stock = self._create_quarantine_order()
                production.picking_type_id.with_context(
                    **{QUARANTINE_CONTEXT: QUARANTINE_OPERATION}
                ).write({'quality_quarantine_location_id': False})
                if result == 'pass':
                    production.workorder_ids.button_start(bypass=True)
                    production.set_qty_producing()
                    self._pass_quarantine_check(check)
                    production._post_inventory()
                    self.assertEqual(production.move_finished_ids.location_dest_id, stock)
                    self.assertEqual(production.move_finished_ids.state, 'done')
                    continue
                if result == 'fail':
                    check.do_fail()
                with self.assertRaisesRegex(UserError, "Карантин не налаштовано"), self.cr.savepoint():
                    production._post_inventory()
                self.assertFalse(production.move_finished_ids.filtered(lambda move: move.state == 'done'))

    def test_final_only_status_does_not_treat_one_sample_as_the_batch(self):
        production, _, _quarantine, _stock = self._create_quarantine_order(controlled=False)
        point = self._create_visual_only_point('Final QA summary')
        point.x_control_stage = 'final'
        final = self._create_check_for_point(
            point, production_id=production.id, workorder_id=production.workorder_ids.id,
            product_id=production.product_id.id, company_id=production.company_id.id,
        )
        self.assertTrue(production._quality_blocking_final_checks())
        self.assertFalse(production.quality_business_distribution)
        sample = self._add_sample(final)
        final.update_measurement_visual_result(sample.id, 'yes')
        final.do_pass()
        self.assertFalse(production._quality_blocking_final_checks())
        self.assertIn('Фінальний контроль пройдено', production.quality_business_result)
        self.assertFalse(production.quality_business_distribution)

    def test_failed_final_matrix_overrides_good_intermediate_summary(self):
        production, check, quarantine, stock = self._create_quarantine_order()
        point = self._create_visual_only_point('QA 08496')
        point.x_control_stage = 'final'
        final = self._create_check_for_point(
            point, production_id=production.id, workorder_id=production.workorder_ids.id,
            product_id=production.product_id.id, company_id=production.company_id.id,
        )
        production.workorder_ids.button_start(bypass=True)
        production.set_qty_producing()
        self._pass_quarantine_check(check)
        self.assertEqual(check.quality_state, 'pass')
        self.assertIn('фінального контролю', production.quality_business_result)
        self.assertFalse(production.quality_business_distribution)
        self._add_sample(final)
        final.update_measurement_visual_result(final.sample_ids.id, 'no')
        final.do_fail()
        self.assertEqual(final.quality_state, 'fail')
        self.assertIn('Випуск заблоковано', production.quality_business_result)
        self.assertFalse(production.quality_business_distribution)
        self.env.invalidate_all()
        self.assertIn('Випуск заблоковано', production.quality_business_result)
        self.assertFalse(production.quality_business_distribution)
        with self.assertRaisesRegex(UserError, 'фінального контролю'), self.cr.savepoint():
            production._post_inventory()
        self.assertFalse(production.quality_disposition_ids)
        self.assertFalse(production.move_finished_ids.filtered(lambda move: move.state == 'done'))

    def test_archived_point_full_fail_retains_disposition_after_fresh_read(self):
        from ..models.production_release import PRODUCTION_DISPOSITION_CONTEXT, PRODUCTION_DISPOSITION_OPERATION

        production, check, quarantine, _stock = self._create_quarantine_order()
        production.with_context(**{PRODUCTION_DISPOSITION_CONTEXT: PRODUCTION_DISPOSITION_OPERATION}).write({
            'quality_partial_release_enabled': True})
        production.workorder_ids.button_start(bypass=True)
        production.set_qty_producing()
        check.get_measurement_matrix_data()
        for sample in check.sample_ids:
            check.update_measurement_visual_result(sample.id, 'no')
        check.do_fail()
        point = check.point_id
        point.write({'active': False})
        self.env.invalidate_all()
        production.button_mark_done()
        self.env.invalidate_all()
        self.assertEqual(production.quality_quarantine_point_ids, point)
        decision = production.quality_disposition_ids
        self.assertEqual(len(decision), 1)
        self.assertEqual(decision.check_ids, check)
        self.assertEqual((decision.good_qty, decision.bad_qty, decision.released_qty), (0, 5, 0))
        self.assertEqual(production.move_finished_ids.location_dest_id, quarantine)
        production.sudo()._quality_release_if_passed()
        self.env.invalidate_all()
        self.assertEqual(production.quality_disposition_ids, decision)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')

    def test_final_matrix_fail_blocks_inventory_before_stock_posting(self):
        production, _, quarantine, stock = self._create_quarantine_order(controlled=False)
        point = self._create_visual_only_point('Обов’язковий фінальний контроль')
        point.x_control_stage = 'final'
        final = self._create_check_for_point(
            point, production_id=production.id, workorder_id=production.workorder_ids.id,
            product_id=production.product_id.id, company_id=production.company_id.id,
        )
        self.assertEqual(final.x_control_stage, 'final')
        self.assertTrue(final.measurement_matrix_required)
        action = final.action_open_shop_floor_matrix()
        self.assertEqual(action['res_id'], final.id)
        self.assertEqual(action['views'], [(self.env.ref('quality_vataga.quality_check_shop_floor_matrix_form').id, 'form')])
        self.assertTrue(final.get_measurement_matrix_data()['manual_samples'])
        final.do_fail()
        self.assertEqual(final.quality_state, 'fail')
        with self.assertRaisesRegex(UserError, "фінального контролю"), self.cr.savepoint():
            production._post_inventory()
        self.assertFalse(production.move_finished_ids.filtered(lambda move: move.state == 'done'))
        for location in (stock, quarantine):
            self.assertEqual(self.env['stock.quant']._get_available_quantity(
                production.product_id, location, lot_id=production.lot_producing_id), 0)

    def _pass_quarantine_check(self, check):
        data = check.get_measurement_matrix_data()
        self.assertTrue(data['samples'])
        for sample in data['samples']:
            check.update_measurement_visual_result(sample['id'], 'yes')
        check.do_pass()

    def _stage_c_order(self, *, second_check=False):
        from ..models.production_release import PRODUCTION_DISPOSITION_CONTEXT, PRODUCTION_DISPOSITION_OPERATION
        from ..models.production_residual_stock import case_context
        production, check, quarantine, stock = self._create_quarantine_order()
        checks = check
        if second_check:
            point = check.point_id.copy({'title': 'Друга обов’язкова QC випадку C'})
            checks |= self._create_check_for_point(point, production_id=production.id,
                                                   workorder_id=check.workorder_id.id,
                                                   product_id=production.product_id.id,
                                                   company_id=production.company_id.id)
        production.with_context(**{PRODUCTION_DISPOSITION_CONTEXT: PRODUCTION_DISPOSITION_OPERATION}).write({
            'quality_partial_release_enabled': True})
        # Disposable Q13 fixture only. Public activation stays new-MO/CAB-only.
        production.with_context(case_context(self.env)).write({'quality_production_case_enabled': True})
        production.button_mark_done()
        for item in checks:
            item.get_measurement_matrix_data()
        return production, checks, quarantine, stock

    def _stage_c_results(self, check, good, *, legacy=True):
        for index, sample in enumerate(check.sample_ids):
            check.update_measurement_visual_result(sample.id, 'yes' if index < good else 'no')
        check.do_fail() if good < 5 else check.do_pass()
        if legacy:
            from ..models.production_residual_stock import case_context
            check.production_id.quality_production_case_ids.with_context(case_context(self.env)).write({'production_native_operations': False})

    def _stage_c_approve(self, alert, decision='scrap'):
        board = self._stage_c_user('critical-board-%s' % alert.id,
                                   ['quality.group_quality_manager', 'stock.group_stock_user', 'mrp.group_mrp_user'])
        master = self._stage_c_user('critical-master-%s' % alert.id, ['quality_vataga.group_quality_production_master'])
        category = self.env['approval.category'].create({
            'name': 'Isolated explicitly configured C MRB %s' % alert.id,
            'company_id': alert.company_id.id, 'approval_minimum': 1,
            'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': board.id, 'required': True})]})
        team = self.env['quality.alert.team'].create({
            'name': 'Isolated C MRB %s' % alert.id, 'quality_mrb_category_id': category.id})
        alert.with_env(self.env).write({'team_id': team.id})
        alert = alert.with_user(board)
        alert.write({'decision_type': decision, 'approval_user_id': board.id,
                     'reason_id': self._stage_c_root_cause().id,
                     'production_master_id': master.id, 'production_assignment_reason': 'Ізольоване призначення критичного випадку',
                     'decision_reason': 'Ізольований ORM-тест C: підтверджений залишок'})
        alert.with_user(master).action_send_for_board_approval()
        alert.quality_mrb_request_id.with_user(board).action_approve()
        return alert

    def _stage_c_root_cause(self):
        model = self.env['quality.alert']._fields['reason_id'].comodel_name
        return self.env[model].create({'name': 'AQC-C-TEST: якість частин'})

    def _stage_c_user(self, suffix, group_names):
        groups = self.env.ref('base.group_user')
        for name in group_names:
            groups |= self.env.ref(name)
        return self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'C isolated ' + suffix, 'login': 'stage-c-' + suffix,
            'email': 'stage-c-' + suffix + '@example.invalid',
            'company_id': self.env.company.id, 'company_ids': [Command.set(self.env.company.ids)],
            'groups_id': [Command.set(groups.ids)],
        })

    def _stage_c_ordinary(self, *, good=3, decision='scrap'):
        production, check, quarantine, stock = self._stage_c_order()
        self._stage_c_results(check, good)
        alert = production.quality_production_case_ids
        coordinator = self._stage_c_user('coordinator-%s' % production.id, ['quality.group_quality_manager'])
        master = self._stage_c_user('master-%s' % production.id, ['quality_vataga.group_quality_production_master'])
        executor = self._stage_c_user('executor-%s' % production.id,
                                    ['quality_vataga.group_quality_production_executor', 'stock.group_stock_user'])
        alert.with_user(coordinator).write({
            'production_master_id': master.id, 'production_executor_id': executor.id,
            'production_assignment_reason': 'Isolated C assignment',
        })
        alert.with_user(master).write({'decision_type': decision, 'decision_reason': 'Confirmed ordinary defect',
                                      'reason_id': self._stage_c_root_cause().id})
        return production, check, quarantine, stock, alert, coordinator, master, executor

    def test_stage_c_root_cause_auto_alert_does_not_require_reason(self):
        production, check, _quarantine, _stock = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        self.assertEqual(len(alert), 1)
        self.assertFalse(alert.reason_id)
        self.assertFalse(alert.production_current_decision_id)
        self.assertEqual(production.quality_disposition_ids.remaining_qty, 2)

    def test_stage_c_root_cause_non_c_board_retains_existing_approval(self):
        board = self._stage_c_user('root-cause-legacy-board', ['quality.group_quality_manager'])
        alert = self.env['quality.alert'].with_user(board).create({
            'name': 'AQC-C-TEST: legacy non-C approval', 'decision_type': 'scrap',
            'approval_user_id': board.id, 'company_id': self.env.company.id,
        })
        self.assertFalse(alert.production_case_mo_id)
        self.assertFalse(alert.reason_id)
        alert.action_send_for_board_approval()
        alert.action_approve_technical_board()
        self.assertTrue(alert.is_approved)

    def test_stage_c_root_cause_ordinary_refuses_before_any_stock_operation(self):
        production, check, _q, _s, alert, _coordinator, master, _executor = self._stage_c_ordinary()
        alert.with_user(master).write({'reason_id': False})
        with self.assertRaisesRegex(UserError, 'першопричину'), self.cr.savepoint():
            alert.with_user(master).action_confirm_ordinary_production()
        self.assertFalse(alert.production_current_decision_id)
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertEqual(production.quality_disposition_ids.remaining_qty, 2)
        self.assertEqual(check.quality_state, 'fail')
        alert.with_user(master).write({'reason_id': self._stage_c_root_cause().id})
        alert.with_user(master).action_confirm_ordinary_production()
        self.assertTrue(alert.production_current_decision_id)

    def test_stage_c_root_cause_audit_survives_catalog_rename_and_reconfirmation(self):
        _production, _check, _q, _s, alert, coordinator, master, _executor = self._stage_c_ordinary()
        cause = alert.reason_id
        old_name = cause.display_name
        alert.with_user(master).action_confirm_ordinary_production()
        original = alert.production_current_decision_id
        original_text = original.reason
        self.assertIn(old_name, original_text)
        self.assertIn('[ID %s]' % cause.id, original_text)
        replacement = self._stage_c_root_cause()
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(coordinator).write({'reason_id': replacement.id})
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(master).write({'reason_id': False})
        cause.write({'name': 'AQC-C-TEST: перейменована причина'})
        self.assertEqual(original.reason, original_text)
        alert.with_user(coordinator).write({'production_assignment_reason': 'Review cause before execution'})
        alert.with_user(coordinator).action_revoke_ordinary_production()
        alert.with_user(master).write({'reason_id': replacement.id})
        alert.with_user(master).action_confirm_ordinary_production()
        self.assertNotEqual(alert.production_current_decision_id, original)
        self.assertEqual(original.reason, original_text)
        self.assertIn('[ID %s]' % replacement.id, alert.production_current_decision_id.reason)

    def test_stage_c_root_cause_escalation_allowed_but_board_approval_requires_reason(self):
        production, _check, _q, _s, alert, coordinator, master, _executor = self._stage_c_ordinary()
        board = self._stage_c_user('root-cause-board', ['quality.group_quality_manager',
                                                      'stock.group_stock_user', 'mrp.group_mrp_user'])
        category = self.env['approval.category'].create({
            'name': 'Isolated root-cause MRB', 'company_id': alert.company_id.id,
            'approval_minimum': 1, 'manager_approval': False, 'approver_sequence': False,
            'approver_ids': [Command.create({'user_id': board.id, 'required': True})]})
        alert.team_id.with_env(self.env).write({'quality_mrb_category_id': category.id})
        alert.with_user(coordinator).write({'approval_user_id': board.id, 'reason_id': False})
        alert.with_user(master).action_send_for_board_approval()
        self.assertEqual(alert.production_route, 'board')
        with self.assertRaisesRegex(UserError, 'першопричину'), self.cr.savepoint():
            alert.quality_mrb_request_id.with_user(board).action_approve()
        self.assertFalse(alert.is_approved)
        self.assertFalse(alert.production_current_decision_id)
        self.assertEqual(production.quality_disposition_ids.remaining_qty, 2)
        previous = alert.quality_mrb_request_id
        self.env['quality.mrb.return'].with_user(coordinator).create({
            'request_id': previous.id, 'mode': 'revise',
            'reason': 'Root cause established; submit a fresh immutable version'}).action_confirm()
        alert.with_user(board).write({'reason_id': self._stage_c_root_cause().id})
        alert.with_user(master).action_send_for_board_approval()
        alert.quality_mrb_request_id.with_user(board).action_approve()
        self.assertTrue(alert.is_approved)
        self.assertTrue(previous.quality_mrb_invalidated_at)
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(board).write({'reason_id': False})

    def test_stage_c_root_cause_d_request_preserves_stock_and_repeat(self):
        production, check, _q, _s, alert, _coordinator, master, executor = self._stage_c_ordinary(decision='unbuild')
        alert.with_user(master).write({'reason_id': False})
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(master).action_confirm_ordinary_production()
        self.assertFalse(alert.production_d_requested_at)
        alert.with_user(master).write({'reason_id': self._stage_c_root_cause().id})
        alert.with_user(master).action_confirm_ordinary_production()
        alert.with_user(executor).action_execute_ordinary_production()
        requested_at = alert.production_d_requested_at
        alert.with_user(executor).action_execute_ordinary_production()
        self.assertEqual(alert.production_d_requested_at, requested_at)
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertFalse(self.env['mrp.unbuild'].search([('mo_id', '=', production.id)]))
        self.assertEqual(production.quality_disposition_ids.remaining_qty, 2)
        self.assertEqual(check.quality_state, 'fail')

    def test_stage_c_authority_ordinary_separate_actors_and_idempotent_scrap(self):
        production, check, _quarantine, _stock, alert, _coordinator, master, executor = self._stage_c_ordinary()
        self.assertFalse(master.has_group('stock.group_stock_user'))
        self.assertFalse(master.has_group('quality_vataga.group_quality_board_approval'))
        self.assertFalse(executor.has_group('quality_vataga.group_quality_board_approval'))
        snapshot = production.quality_disposition_ids.snapshot
        alert.with_user(master).action_confirm_ordinary_production()
        decision = alert.production_current_decision_id
        self.assertEqual((decision.actor_id, decision.master_id, decision.executor_id), (master, master, executor))
        self.assertFalse(alert.is_approved)
        alert.with_user(executor).action_execute_ordinary_production()
        operation = alert.production_residual_operation_ids
        self.assertEqual((operation.quantity, operation.executed_by_id, operation.decision_id), (2, executor, decision))
        self.assertEqual((production.quality_disposition_ids.released_qty, production.quality_disposition_ids.remaining_qty), (3, 0))
        alert.with_user(executor).action_execute_ordinary_production()
        self.assertEqual(alert.production_residual_operation_ids, operation)
        self.assertEqual((check.quality_state, production.quality_disposition_ids.snapshot), ('fail', snapshot))
        for button in (production.button_scrap, production.button_unbuild):
            self.assertEqual(button()['res_id'], alert.id, 'Completed cases open their history, never a second disposal')

    def test_stage_c_authority_dual_role_master_cannot_execute_own_case(self):
        _production, _check, _q, _s, alert, coordinator, master, executor = self._stage_c_ordinary()
        master.groups_id = [Command.link(self.env.ref('quality_vataga.group_quality_production_executor').id),
                            Command.link(self.env.ref('stock.group_stock_user').id)]
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(coordinator).write({'production_executor_id': master.id})
        self.assertEqual(alert.production_executor_id, executor)
        alert.with_user(master).action_confirm_ordinary_production()
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(master).action_execute_ordinary_production()
        self.assertFalse(alert.production_residual_operation_ids)

    def test_stage_c_authority_unassigned_users_and_board_rpc_cannot_execute_ordinary(self):
        _production, _check, _q, _s, alert, _coordinator, master, executor = self._stage_c_ordinary()
        outsider = self._stage_c_user('outsider-%s' % alert.id,
                                     ['quality.group_quality_user', 'stock.group_stock_user',
                                      'quality_vataga.group_quality_production_master',
                                      'quality_vataga.group_quality_production_executor'])
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(outsider).action_confirm_ordinary_production()
        alert.with_user(master).action_confirm_ordinary_production()
        for user in (outsider, master):
            with self.assertRaises(AccessError), self.cr.savepoint():
                alert.with_user(user).action_execute_ordinary_production()
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(executor).write({'description': 'Executor cannot edit the alert'})
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(master).action_execute_board_quarantine()

    def test_stage_c_authority_only_coordinator_assigns_without_granting_groups(self):
        _production, _check, _q, _s, alert, coordinator, master, executor = self._stage_c_ordinary()
        before = (master.groups_id, executor.groups_id)
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(master).write({'production_executor_id': master.id})
        no_stock = self._stage_c_user('no-stock-%s' % alert.id, ['quality_vataga.group_quality_production_executor'])
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(coordinator).write({'production_executor_id': no_stock.id})
        self.assertFalse(no_stock.has_group('stock.group_stock_user'))
        self.assertEqual((master.groups_id, executor.groups_id), before)
        self.assertEqual(alert.production_executor_id, executor)

    def test_stage_c_authority_ordinary_d_request_has_no_stock_movement(self):
        production, _check, _q, _s, alert, _coordinator, master, executor = self._stage_c_ordinary(decision='unbuild')
        alert.with_user(master).action_confirm_ordinary_production()
        alert.with_user(executor).action_execute_ordinary_production()
        stamp = alert.production_d_requested_at
        self.assertTrue(stamp)
        self.assertEqual(alert.production_d_requested_by_id, executor)
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertFalse(self.env['mrp.unbuild'].search([('mo_id', '=', production.id)]))
        self.assertEqual((production.quality_disposition_ids.released_qty, production.quality_disposition_ids.remaining_qty), (3, 2))
        alert.with_user(executor).action_execute_ordinary_production()
        self.assertEqual(alert.production_d_requested_at, stamp)

    def test_stage_c_authority_revoke_requires_new_confirmation_and_keeps_history(self):
        _production, _check, _q, _s, alert, coordinator, master, executor = self._stage_c_ordinary()
        alert.with_user(master).action_confirm_ordinary_production()
        original = alert.production_current_decision_id
        alert.with_user(coordinator).write({'production_assignment_reason': 'Executor reassignment'})
        alert.with_user(coordinator).action_revoke_ordinary_production()
        self.assertFalse(alert.production_current_decision_id)
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(executor).action_execute_ordinary_production()
        alert.with_user(master).action_confirm_ordinary_production()
        self.assertNotEqual(alert.production_current_decision_id, original)
        self.assertEqual(original.event, 'confirmed')
        self.assertEqual(len(alert.production_decision_ids.filtered(lambda row: row.event == 'revoked')), 1)
        with self.assertRaises(AccessError):
            original.write({'reason': 'Cannot rewrite history'})
        alert.with_user(executor).action_execute_ordinary_production()
        self.assertEqual(alert.production_residual_operation_ids.decision_id, alert.production_current_decision_id)

    def test_stage_c_authority_forged_route_and_decision_are_blocked(self):
        _production, _check, _q, _s, alert, _coordinator, master, _executor = self._stage_c_ordinary()
        for values in ({'production_route': 'ordinary'}, {'production_current_decision_id': False}):
            with self.assertRaises(AccessError), self.cr.savepoint():
                alert.with_user(master).with_context(quality_vataga_production_case=True).write(values)
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.env['quality.production.case.decision'].with_user(master).create({
                'alert_id': alert.id, 'route': 'ordinary', 'event': 'confirmed', 'actor_id': master.id, 'reason': 'Forged'})

    def test_stage_c_authority_full_fail_separate_actors_scrap_only_five(self):
        production, check, _q, _s, alert, _coordinator, master, executor = self._stage_c_ordinary(good=0)
        alert.with_user(master).action_confirm_ordinary_production()
        alert.with_user(executor).action_execute_ordinary_production()
        self.assertEqual(alert.production_residual_operation_ids.quantity, 5)
        self.assertEqual((production.quality_disposition_ids.released_qty, production.quality_disposition_ids.remaining_qty), (0, 0))
        self.assertEqual(check.quality_state, 'fail')

    def test_stage_c_authority_critical_keeps_board_executor_and_rejects_master(self):
        production, check, _q, _s = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        alert = self._stage_c_approve(alert)
        self.assertEqual(alert.production_route, 'board')
        self.assertFalse(alert.production_executor_id)
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(alert.production_master_id).action_confirm_ordinary_production()
        alert.action_execute_board_quarantine()
        self.assertEqual(alert.production_residual_operation_ids.executed_by_id, alert.env.user)
        self.assertEqual((production.quality_disposition_ids.released_qty, production.quality_disposition_ids.remaining_qty), (3, 0))

    def test_stage_c_authority_revoked_role_blocks_stock_execution(self):
        production, _check, _q, _s, alert, _coordinator, master, executor = self._stage_c_ordinary()
        alert.with_user(master).action_confirm_ordinary_production()
        executor.groups_id = [Command.unlink(self.env.ref('quality_vataga.group_quality_production_executor').id)]
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(executor).action_execute_ordinary_production()
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertEqual(production.quality_disposition_ids.remaining_qty, 2)

    def test_stage_c_authority_cross_company_assignment_is_rejected(self):
        _production, _check, _q, _s, alert, coordinator, _master, executor = self._stage_c_ordinary()
        company = self.env['res.company'].create({'name': 'C different assignment company'})
        foreign = self._stage_c_user('foreign-%s' % alert.id,
                                    ['quality_vataga.group_quality_production_executor', 'stock.group_stock_user'])
        foreign.write({'company_id': company.id, 'company_ids': [Command.set(company.ids)]})
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(coordinator).write({'production_executor_id': foreign.id})
        self.assertEqual(alert.production_executor_id, executor)

    def test_stage_c_authority_all_pass_keeps_b_release_without_case(self):
        production, check, _q, _s = self._stage_c_order()
        self._stage_c_results(check, 5)
        self.assertEqual(production.quality_disposition_ids.released_qty, 5)
        self.assertFalse(production.quality_production_case_ids)
        self.assertEqual(check.quality_state, 'pass')

    def test_stage_c_authority_pending_samples_block_master_confirmation(self):
        production, check, _q, _s = self._stage_c_order()
        check.update_measurement_visual_result(check.sample_ids[0].id, 'no')
        check.do_fail()
        alert = production.quality_production_case_ids
        coordinator = self._stage_c_user('pending-coordinator-%s' % alert.id, ['quality.group_quality_manager'])
        master = self._stage_c_user('pending-master-%s' % alert.id, ['quality_vataga.group_quality_production_master'])
        executor = self._stage_c_user('pending-executor-%s' % alert.id,
                                    ['quality_vataga.group_quality_production_executor', 'stock.group_stock_user'])
        alert.with_user(coordinator).write({'production_master_id': master.id, 'production_executor_id': executor.id,
                                            'production_assignment_reason': 'Pending assignment'})
        alert.with_user(master).write({'decision_type': 'scrap', 'decision_reason': 'Pending sample result'})
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.with_user(master).action_confirm_ordinary_production()
        self.assertFalse(alert.production_current_decision_id)
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertEqual((alert.production_case_produced_qty, alert.production_case_held_qty), (5, 5))

    def test_stage_c_authority_scoped_read_preserves_existing_mrp_rights(self):
        production, check, _q, _s, alert, _coordinator, master, executor = self._stage_c_ordinary()
        self.assertEqual(production.with_user(master).read(['state'])[0]['state'], 'done')
        self.assertEqual(check.with_user(master).read(['quality_state'])[0]['quality_state'], 'fail')
        self.assertEqual(alert.with_user(executor).read(['production_route'])[0]['production_route'], 'unclassified')
        other = self.env['mrp.production'].create({'product_id': production.product_id.id, 'product_qty': 1,
                                                   'picking_type_id': production.picking_type_id.id})
        with self.assertRaises(AccessError), self.cr.savepoint():
            other.with_user(master).read(['state'])
        master.groups_id = [Command.link(self.env.ref('mrp.group_mrp_user').id)]
        self.assertEqual(other.with_user(master).read(['state'])[0]['state'], 'draft')

    def test_stage_c_authority_reuses_alert_navigation_without_narrowing_open_menus(self):
        quality = self.env.ref('quality.group_quality_user')
        master = self.env.ref('quality_vataga.group_quality_production_master')
        executor = self.env.ref('quality_vataga.group_quality_production_executor')
        action = self.env['ir.actions.act_window'].create({
            'name': 'C navigation contract', 'res_model': 'quality.alert', 'view_mode': 'tree,form',
            'groups_id': [Command.set(quality.ids)]})
        parent = self.env['ir.ui.menu'].create({'name': 'C existing root', 'groups_id': [Command.set(quality.ids)]})
        menu = self.env['ir.ui.menu'].create({'name': 'C existing alerts', 'parent_id': parent.id,
                                             'action': 'ir.actions.act_window,%s' % action.id,
                                             'groups_id': [Command.set(quality.ids)]})
        open_menu = self.env['ir.ui.menu'].create({'name': 'Unrestricted alerts',
                                                  'action': 'ir.actions.act_window,%s' % action.id})
        self.env['ir.ui.menu'].sudo()._configure_production_case_navigation()
        for record in (action, parent, menu):
            self.assertTrue(quality | master | executor <= record.groups_id)
        self.assertFalse(open_menu.groups_id)

    def test_stage_c_authority_non_quality_mrp_keeps_standard_mo_access(self):
        production, check, _q, _s = self._stage_c_order()
        self._stage_c_results(check, 3)
        operator = self._stage_c_user('ordinary-mrp-%s' % production.id, ['mrp.group_mrp_user'])
        self.assertEqual(production.with_user(operator).read(['state'])[0]['state'], 'done')
        self.assertNotIn('quality_production_case_ids', production.with_user(operator).fields_get())
        self.assertNotIn('production_case_ids', production.quality_disposition_ids.with_user(operator).fields_get())

    def test_stage_c_authority_custom_legacy_read_is_preserved_without_widening_write(self):
        _production, _check, _q, _s, alert, _coordinator, _master, _executor = self._stage_c_ordinary()
        legacy = self.env['res.groups'].create({'name': 'Isolated ERP-UA-like read-only Alert role'})
        self.env['ir.model.access'].create({
            'name': 'Isolated existing read-only grant', 'model_id': self.env['ir.model']._get_id('quality.alert'),
            'group_id': legacy.id, 'perm_read': True, 'perm_write': False, 'perm_create': False, 'perm_unlink': False})
        reader = self._stage_c_user('custom-reader-%s' % alert.id, ['quality_vataga.group_quality_production_master'])
        reader.groups_id = [Command.link(legacy.id)]
        self.assertEqual(alert.with_user(reader).read(['name'])[0]['id'], alert.id)
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_user(reader).write({'description': 'Read access must not widen master write access'})

    def _stage_c_g01(self):
        production, check, quarantine, stock = self._stage_c_order()
        self._stage_c_results(check, 3)
        user = self._stage_c_user('g01-stock-%s' % production.id, ['stock.group_stock_user', 'mrp.group_mrp_user'])
        values = {'product_id': production.product_id.id, 'product_uom_id': production.product_uom_id.id,
                  'scrap_qty': 2, 'location_id': stock.id}
        return production, quarantine, stock, user, values

    def test_stage_c_g01_workorder_create_and_default_cannot_scrap_released_stock(self):
        production, quarantine, stock, user, values = self._stage_c_g01()
        workorder = production.workorder_ids[:1]
        self.assertTrue(workorder)
        count = self.env['stock.scrap'].search_count([])
        for context, extra in (({}, {'workorder_id': workorder.id}), ({'default_workorder_id': workorder.id}, {})):
            with self.assertRaises(UserError), self.cr.savepoint():
                self.env['stock.scrap'].with_user(user).with_context(context).create(dict(values, **extra))
        self.assertEqual(self.env['stock.scrap'].search_count([]), count)
        for location, quantity in ((quarantine, 2), (stock, 3)):
            self.assertEqual(self.env['stock.quant']._get_available_quantity(
                production.product_id, location, lot_id=production.lot_producing_id, strict=True), quantity)

    def test_stage_c_g01_write_and_contradictory_links_are_blocked(self):
        production, _q, _s, user, values = self._stage_c_g01()
        scrap = self.env['stock.scrap'].with_user(user).create(values)
        with self.assertRaises(UserError), self.cr.savepoint():
            scrap.write({'workorder_id': production.workorder_ids[:1].id})
        self.assertFalse(scrap.workorder_id)
        other = self.env['mrp.production'].create({'product_id': production.product_id.id, 'product_qty': 1,
                                                   'picking_type_id': production.picking_type_id.id})
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['stock.scrap'].with_user(user).create(dict(values, production_id=other.id,
                                                               workorder_id=production.workorder_ids[:1].id))
        self.assertEqual(scrap.state, 'draft')

    def test_stage_c_g01_direct_posting_and_link_stripping_are_blocked(self):
        from ..models.production_residual_stock import case_context
        production, quarantine, stock, user, values = self._stage_c_g01()
        latent = self.env['stock.scrap'].with_context(case_context(self.env)).create(dict(
            values, workorder_id=production.workorder_ids[:1].id,
            production_id=production.id, quality_production_case_id=production.quality_production_case_ids.id))
        public = latent.with_context({}).with_user(user)
        for method in ('action_validate', 'do_scrap'):
            with self.assertRaises(UserError), self.cr.savepoint():
                getattr(public, method)()
        with self.assertRaises(UserError), self.cr.savepoint():
            public.write({'workorder_id': False, 'production_id': False, 'quality_production_case_id': False})
        self.assertEqual(latent.state, 'draft')
        for location, quantity in ((quarantine, 2), (stock, 3)):
            self.assertEqual(self.env['stock.quant']._get_available_quantity(
                production.product_id, location, lot_id=production.lot_producing_id, strict=True), quantity)

    def test_stage_c_g01_stock_move_cannot_attach_to_protected_scrap(self):
        from ..models.production_residual_stock import case_context
        production, _q, stock, user, values = self._stage_c_g01()
        latent = self.env['stock.scrap'].with_context(case_context(self.env)).create(dict(
            values, workorder_id=production.workorder_ids[:1].id))
        move_values = {'name': 'Forged extra C scrap move', 'product_id': production.product_id.id,
                       'product_uom': production.product_uom_id.id, 'product_uom_qty': 2,
                       'location_id': stock.id, 'location_dest_id': stock.id}
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['stock.move'].with_user(user).create(dict(move_values, scrap_id=latent.id))
        move = self.env['stock.move'].with_user(user).create(move_values)
        with self.assertRaises(UserError), self.cr.savepoint():
            move.write({'scrap_id': latent.id})
        self.assertFalse(move.scrap_id)
        self.assertFalse(latent.move_ids)

    def test_stage_c_partial_scrap_preserves_released_three_qc_and_source(self):
        production, check, quarantine, stock = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        decision = production.quality_disposition_ids
        self.assertEqual(len(alert), 1)
        self.assertEqual((decision.released_qty, decision.remaining_qty), (3, 2))
        original = (check.control_date, check.quality_state, decision.snapshot,
                    production.move_finished_ids.filtered(lambda move: not move.scrapped).quantity)
        alert = self._stage_c_approve(alert)
        self.assertEqual(alert.production_residual_approval[0]['quantity'], 2)
        alert.action_execute_board_quarantine()
        self.assertEqual((decision.released_qty, decision.disposed_qty, decision.remaining_qty), (3, 2, 0))
        operation = alert.production_residual_operation_ids
        self.assertEqual((len(operation), operation.quantity, operation.scrap_id.state), (1, 2, 'done'))
        self.assertEqual(operation.scrap_id.move_ids.location_id, quarantine)
        self.assertEqual((check.control_date, check.quality_state, decision.snapshot,
                          production.move_finished_ids.filtered(lambda move: not move.scrapped).quantity), original)
        alert.action_execute_board_quarantine()
        self.assertEqual(alert.production_residual_operation_ids, operation)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.filtered(lambda move: move.state == 'done').quantity, 3)

    def test_stage_c_all_fail_scrap_cancels_only_unposted_release(self):
        production, check, _quarantine, _stock = self._stage_c_order()
        self._stage_c_results(check, 0)
        alert = production.quality_production_case_ids
        alert = self._stage_c_approve(alert)
        alert.action_execute_board_quarantine()
        self.assertEqual((production.quality_disposition_ids.released_qty,
                          production.quality_disposition_ids.remaining_qty), (0, 0))
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'cancel')
        self.assertEqual(alert.production_residual_operation_ids.quantity, 5)

    def test_stage_c_d_request_keeps_quarantine_and_has_no_unbuild(self):
        production, check, _quarantine, _stock = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        alert = self._stage_c_approve(alert, 'unbuild')
        alert.action_execute_board_quarantine()
        self.assertTrue(alert.production_d_requested_at)
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertEqual(production.quality_disposition_ids.remaining_qty, 2)
        self.assertFalse(self.env['mrp.unbuild'].search([('mo_id', '=', production.id)]))
        alert.action_execute_board_quarantine()
        self.assertEqual(production.quality_disposition_ids.remaining_qty, 2)

    def test_stage_c_multiple_qcs_and_repeats_have_one_alert_and_evidence(self):
        production, checks, _quarantine, _stock = self._stage_c_order(second_check=True)
        self._stage_c_results(checks[0], 0)
        alert = production.quality_production_case_ids
        self.assertEqual(len(alert), 1)
        self.assertFalse(alert.production_case_ready)
        self._stage_c_results(checks[1], 0)
        self.assertEqual(production.quality_production_case_ids, alert)
        self.assertEqual(len(alert.production_case_evidence), 2)
        evidence = dict(alert.production_case_evidence)
        checks[0].do_fail()
        self.assertEqual(alert.production_case_evidence, evidence)
        self.assertEqual(checks[0].do_alert()['res_id'], alert.id)
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['quality.alert'].create({'check_id': checks[0].id, 'team_id': checks[0].team_id.id})

    def test_stage_c_pending_fail_creates_alert_without_processing(self):
        production, check, _quarantine, _stock = self._stage_c_order()
        check.update_measurement_visual_result(check.sample_ids[0].id, 'no')
        check.do_fail()
        alert = production.quality_production_case_ids
        self.assertEqual(len(alert), 1)
        self.assertFalse(production.quality_disposition_ids)
        self.assertFalse(alert.production_case_ready)
        self.assertEqual((alert.production_case_produced_qty, alert.production_case_held_qty), (5, 5))
        with self.assertRaises(UserError), self.cr.savepoint():
            self._stage_c_approve(alert)
        self.assertFalse(alert.production_residual_operation_ids)

    def test_stage_c_direct_stock_and_forged_audit_are_blocked(self):
        production, check, _quarantine, stock = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        with self.assertRaises(AccessError):
            alert.write({'production_residual_approval': [{'quantity': 5}]})
        with self.assertRaises(AccessError):
            production.write({'quality_production_case_enabled': False})
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['stock.scrap'].create({'production_id': production.id, 'product_id': production.product_id.id,
                                           'product_uom_id': production.product_uom_id.id, 'scrap_qty': 2,
                                           'location_id': stock.id})
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['mrp.unbuild'].create({'mo_id': production.id, 'product_id': production.product_id.id,
                                           'product_uom_id': production.product_uom_id.id, 'product_qty': 2,
                                           'location_id': stock.id})
        self.assertEqual((production.quality_disposition_ids.released_qty,
                          production.quality_disposition_ids.remaining_qty), (3, 2))

    def test_stage_c_full_pass_has_no_alert_and_old_mo_cannot_opt_in(self):
        production, check, _quarantine, _stock = self._stage_c_order()
        self._stage_c_results(check, 5)
        self.assertFalse(production.quality_production_case_ids)
        self.assertEqual(production.quality_disposition_ids.released_qty, 5)
        duplicate = production.copy()
        self.assertFalse(duplicate.quality_production_case_enabled)
        with self.assertRaises(AccessError):
            duplicate.write({'quality_production_case_enabled': True})

    def test_stage_c_unassigned_users_cannot_approve_or_execute(self):
        production, check, _quarantine, _stock = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        alert = self._stage_c_approve(alert)
        for suffix, board in (('master', False), ('other-board', True)):
            groups = self.env.ref('quality.group_quality_user') | self.env.ref('mrp.group_mrp_user')
            if board:
                groups |= self.env.ref('quality_vataga.group_quality_board_approval')
            user = self.env['res.users'].with_context(no_reset_password=True).create({
                'name': 'C isolated %s' % suffix, 'login': 'stage-c-%s' % suffix,
                'company_id': self.env.company.id, 'company_ids': [Command.set(self.env.company.ids)],
                'groups_id': [Command.set(groups.ids)],
            })
            candidate = alert.with_user(user)
            self.assertFalse(candidate.production_case_can_execute)
            with self.assertRaises(AccessError), self.cr.savepoint():
                candidate.action_approve_technical_board()
            with self.assertRaises(AccessError), self.cr.savepoint():
                candidate.action_execute_board_quarantine()
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertEqual(production.quality_disposition_ids.remaining_qty, 2)

    def test_stage_c_approval_does_not_authorize_changed_stock(self):
        from ..models.stock_quarantine import QUARANTINE_CONTEXT, QUARANTINE_OPERATION
        production, check, quarantine, _stock = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        alert = self._stage_c_approve(alert)
        quant = self.env['stock.quant'].search([
            ('product_id', '=', production.product_id.id), ('lot_id', '=', production.lot_producing_id.id),
            ('location_id', '=', quarantine.id),
        ])
        quant.with_context(**{QUARANTINE_CONTEXT: QUARANTINE_OPERATION}).write({'quantity': 1.6})
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.action_execute_board_quarantine()
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertFalse(self.env['stock.scrap'].search([('production_id', '=', production.id)]))
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.quantity, 3)

    def test_stage_c_default_context_and_copies_cannot_forge_case_audit(self):
        production, check, _quarantine, _stock = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        with self.assertRaises(UserError), self.cr.savepoint():
            alert.copy()
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['quality.alert'].with_context(default_check_id=check.id).create({'team_id': check.team_id.id})
        ordinary = self.env['quality.alert'].with_context(
            default_production_case_mo_id=production.id,
            default_production_residual_approval=[{'quantity': 5}],
        ).create({'team_id': check.team_id.id})
        self.assertFalse(ordinary.production_case_mo_id)
        self.assertFalse(ordinary.production_residual_approval)
        with self.assertRaises(AccessError), self.cr.savepoint():
            alert.with_context(quality_vataga_production_case=True).write({'production_case_evidence': {}})
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env['mrp.unbuild'].with_context(default_mo_id=production.id).create({
                'product_id': production.product_id.id, 'product_uom_id': production.product_uom_id.id,
                'product_qty': 2})
        self.assertEqual(production.quality_production_case_ids, alert)

    def _stage_b_order(self):
        from ..models.production_release import PRODUCTION_DISPOSITION_CONTEXT, PRODUCTION_DISPOSITION_OPERATION
        production, check, quarantine, stock = self._create_quarantine_order()
        # This fixture uses its own Q13 warehouse. Public configuration remains
        # CAB-only; the private token isolates the new engine in this test.
        production.with_context(**{PRODUCTION_DISPOSITION_CONTEXT: PRODUCTION_DISPOSITION_OPERATION}).write({
            'quality_partial_release_enabled': True})
        production.button_mark_done()
        check.get_measurement_matrix_data()
        return production, check, quarantine, stock

    def test_stage_b_partial_fail_releases_three_once_and_preserves_five_sources(self):
        production, check, quarantine, stock = self._stage_b_order()
        samples = check.sample_ids.sorted('sample_number')
        for index, sample in enumerate(samples):
            check.update_measurement_visual_result(sample.id, 'yes' if index < 3 else 'no')
        check.do_fail()
        decision = production.quality_disposition_ids
        self.assertEqual((decision.produced_qty, decision.good_qty, decision.bad_qty,
                          decision.released_qty, decision.remaining_qty), (5, 3, 2, 3, 2))
        self.assertEqual(production.move_finished_ids.quantity, 5)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.quantity, 3)
        self.assertEqual(check.quality_state, 'fail')
        self.assertEqual(check.sample_ids, samples)
        quant = self.env['stock.quant']
        self.assertEqual(quant._get_available_quantity(production.product_id, quarantine,
                                                       lot_id=production.lot_producing_id), 2)
        self.assertEqual(quant._get_available_quantity(production.product_id, stock,
                                                       lot_id=production.lot_producing_id), 3)
        before = decision.release_move_ids
        production.sudo()._quality_release_if_passed()
        check.do_fail()
        self.assertEqual(production.quality_disposition_ids, decision)
        self.assertEqual(decision.release_move_ids, before)
        self.assertEqual(decision.released_qty, 3)

    def test_stage_b_pending_samples_cannot_release_known_passes(self):
        production, check, quarantine, stock = self._stage_b_order()
        for sample in check.sample_ids[:3]:
            check.update_measurement_visual_result(sample.id, 'yes')
        production.sudo()._quality_release_if_passed()
        self.assertFalse(production.quality_disposition_ids)
        self.assertTrue(production.quality_partial_release_note)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            production.product_id, stock, lot_id=production.lot_producing_id), 0)

    def test_stage_b_full_pass_keeps_original_full_release_path(self):
        production, check, quarantine, stock = self._stage_b_order()
        self._pass_quarantine_check(check)
        decision = production.quality_disposition_ids
        self.assertEqual((decision.produced_qty, decision.good_qty, decision.released_qty,
                          decision.remaining_qty), (5, 5, 5, 0))
        self.assertEqual(production.move_finished_ids.quantity, 5)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'done')

    def test_stage_b_full_fail_keeps_whole_batch_and_blocks_forged_state(self):
        production, check, quarantine, stock = self._stage_b_order()
        for sample in check.sample_ids:
            check.update_measurement_visual_result(sample.id, 'no')
        check.do_fail()
        decision = production.quality_disposition_ids
        self.assertEqual((decision.bad_qty, decision.released_qty, decision.remaining_qty), (5, 0, 5))
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')
        with self.assertRaises(AccessError):
            production.write({'quality_partial_release_enabled': False})
        with self.assertRaises(AccessError):
            decision.write({'good_qty': 5})
        with self.assertRaises(AccessError):
            decision.copy()

    def test_quarantine_pending_and_pass_preserves_batch_and_releases_once(self):
        production, check, quarantine, stock = self._create_quarantine_order()
        product = production.product_id
        lot = production.lot_producing_id
        quant = self.env['stock.quant']
        source_move = production.move_finished_ids
        downstream = self.env['stock.move'].create({
            'name': 'Подальший рух', 'product_id': product.id, 'product_uom': product.uom_id.id,
            'product_uom_qty': 5, 'location_id': stock.id,
            'location_dest_id': self.env.ref('stock.stock_location_customers').id,
            'company_id': production.company_id.id,
            'move_orig_ids': [Command.link(source_move.id)],
        })
        downstream._action_confirm(merge=False)
        production.button_mark_done()
        receipt = production.move_finished_ids
        self.assertEqual(production.state, 'done')
        self.assertEqual(check.quality_state, 'none')
        self.assertEqual(production.quality_quarantine_status, 'pending')
        self.assertEqual(receipt.location_dest_id, quarantine)
        self.assertEqual(receipt.move_line_ids.lot_id, lot)
        self.assertEqual(receipt.quantity, 5)
        release = receipt.quality_release_move_ids
        self.assertEqual(downstream.move_orig_ids, release)
        downstream._action_assign()
        self.assertFalse(downstream.move_line_ids)
        self.assertFalse(quant._get_reserve_quantity(product, quarantine, 5, lot_id=lot))
        self.assertFalse(quant._get_reserve_quantity(product, quarantine.location_id, 5, lot_id=lot))
        self.assertEqual(quant._get_available_quantity(product, quarantine, lot_id=lot), 5)
        with self.assertRaises(UserError), self.cr.savepoint():
            release._action_done()
        with self.assertRaises(UserError), self.cr.savepoint():
            receipt.move_line_ids.write({'quantity': 1})
        with self.assertRaises(UserError), self.cr.savepoint():
            quant.search([('location_id', '=', quarantine.id)]).write({'inventory_quantity': 1})
        self.assertEqual(production.action_open_quarantine_checks()['res_model'], 'quality.check')

        self._pass_quarantine_check(check)
        self.assertEqual(production.quality_quarantine_status, 'pass')
        self.assertEqual(release.state, 'done')
        self.assertEqual(release.company_id, production.company_id)
        self.assertEqual(release.move_line_ids.lot_id, lot)
        self.assertEqual(release.location_dest_id, stock)
        self.assertEqual(release.quantity, 5)
        self.assertFalse(quant._get_available_quantity(product, quarantine, lot_id=lot))
        if 'stock_valuation_layer_ids' in release._fields:
            self.assertFalse(release.stock_valuation_layer_ids)
        check.do_pass()
        self.assertEqual(receipt.quality_release_move_ids, release)

    def test_pass_before_posting_releases_once_even_when_mo_close_is_retried(self):
        production, check, quarantine, stock = self._create_quarantine_order()
        production.workorder_ids.button_start(bypass=True)
        production.set_qty_producing()
        self._pass_quarantine_check(check)
        self.assertNotEqual(production.state, 'done')
        production.button_mark_done()

        receipt = production.move_finished_ids
        release = receipt.quality_release_move_ids
        self.assertEqual(production.state, 'done')
        self.assertEqual(receipt.location_dest_id, quarantine)
        self.assertEqual(release.location_dest_id, stock)
        self.assertEqual(release.state, 'done')
        self.assertEqual(release.move_line_ids.lot_id, production.lot_producing_id)
        self.assertEqual(release.quantity, 5)

        consumption_links = receipt.move_line_ids.consume_line_ids
        self.assertTrue(production.button_mark_done())
        self.assertEqual(receipt.quality_release_move_ids, release)
        self.assertEqual(receipt.move_line_ids.consume_line_ids, consumption_links)

    def test_archived_required_point_survives_post_and_fresh_read(self):
        production, check, quarantine, _stock = self._create_quarantine_order()
        point = check.point_id
        self.assertTrue(point.active)
        check.do_fail()
        point.write({'active': False})
        self.env.invalidate_all()
        production.button_mark_done()
        self.env.invalidate_all()
        self.assertIn(point, production.quality_quarantine_point_ids)
        self.assertIn(point, production._quality_required_points(production._quality_matrix_checks()))
        self.assertEqual(production.quality_quarantine_status, 'fail')
        self.assertEqual(production.move_finished_ids.location_dest_id, quarantine)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')
        self.assertFalse(self.env['quality.point'].search([('id', '=', point.id)]))

    def test_quarantine_fail_and_missing_required_check_hold_output(self):
        production, check, quarantine, _stock = self._create_quarantine_order()
        production.button_mark_done()
        check.do_fail()
        self.assertEqual(check.quality_state, 'fail')
        self.assertEqual(production.quality_quarantine_status, 'fail')
        self.assertEqual(production.move_finished_ids.location_dest_id, quarantine)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')
        alert = self.env['quality.alert'].create({'check_id': check.id, 'team_id': check.team_id.id})
        self.assertEqual(alert.check_id, check)

        # Keep the mandatory point but remove the QC before any product is posted.
        production, _check, quarantine, _stock = self._create_quarantine_order(with_check=False)
        production.button_mark_done()
        self.assertEqual(production.quality_quarantine_status, 'pending')
        self.assertEqual(production.move_finished_ids.location_dest_id, quarantine)

    def test_three_passed_samples_cannot_release_five_produced_pieces(self):
        production, check, quarantine, _stock = self._create_quarantine_order()
        production.workorder_ids.state = 'progress'
        production.qty_producing = 3
        self._pass_quarantine_check(check)
        self.assertEqual(len(check.sample_ids), 3)
        production.qty_producing = 5
        production.button_mark_done()
        self.assertEqual(production.state, 'done')
        self.assertEqual(check.quality_state, 'pass')
        self.assertEqual(production.quality_quarantine_status, 'pending')
        self.assertEqual(production.move_finished_ids.location_dest_id, quarantine)
        self.assertEqual(production.move_finished_ids.quantity, 5)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')

    def test_rework_preserves_numeric_failure_and_logs_only_actual_corrections(self):
        self.quality_point.x_control_stage = 'in_process'
        check = self._create_check()
        check._create_measurement_samples(1, 1, AUTOMATIC_SAMPLE_INITIALIZATION)
        sample = check.sample_ids
        check.update_measurement_visual_result(sample.id, 'yes')
        numeric = sample.measurement_value_ids.filtered(lambda value: value.parameter_type == 'numeric')
        boolean = sample.measurement_value_ids.filtered(lambda value: value.parameter_type == 'boolean')
        text = sample.measurement_value_ids.filtered(lambda value: value.parameter_type == 'string')
        check.update_measurement_value(boolean.id, {'boolean_value': 'yes'})
        check.update_measurement_value(text.id, {'string_value': 'OK', 'manual_result': 'pass'})
        check.update_measurement_value(numeric.id, {'numeric_input': '11'})
        self.assertEqual(sample.sample_result, 'fail')
        check.update_measurement_value(numeric.id, {'numeric_input': '7'})
        self.assertEqual(sample.sample_result, 'pass')
        self.assertTrue(sample.x_was_reworked)
        self.assertEqual(sample.initial_failures[str(numeric.column_id.id)]['value'], 11)
        audit = check.message_ids.filtered(lambda message: 'FAIL на PASS' in message.body)
        self.assertEqual(len(audit), 1)
        self.assertIn('11', audit.body)
        self.assertIn('7', audit.body)
        check.update_measurement_value(numeric.id, {'numeric_input': '7'})
        self.assertEqual(check.message_ids.filtered(lambda message: 'FAIL на PASS' in message.body), audit)
        check.do_fail()
        alert = self.env['quality.alert'].create({'check_id': check.id, 'team_id': check.team_id.id})
        self.assertIn('початкова невідповідність', alert.quality_failure_snapshot)
        self.assertIn('11', alert.description)
        self.assertNotIn(boolean.column_id.parameter_name, alert.description)

    def _fail_held_production(self):
        production, check, quarantine, stock = self._create_quarantine_order()
        production.button_mark_done()
        samples = check.get_measurement_matrix_data()['samples']
        check.update_measurement_visual_result(samples[0]['id'], 'no')
        check.do_fail()
        return production, check, quarantine, stock

    def test_existing_linked_recheck_releases_only_its_original_batch(self):
        production, check, quarantine, stock = self._fail_held_production()
        original_lot = check.automatic_sample_lot_id
        self.assertEqual(quarantine, production.move_finished_ids.location_dest_id)
        with self.assertRaises(UserError):
            check.update_measurement_visual_result(check.sample_ids[0].id, 'yes')
        with self.assertRaises(UserError):
            check.write({'quality_state': 'none'})
        retry = self._create_check_for_point(
            check.point_id, production_id=production.id, workorder_id=check.workorder_id.id,
            product_id=production.product_id.id, lot_id=original_lot.id,
        )
        retry.get_measurement_matrix_data()
        # Seed the stored link of a check created before this workflow was disabled.
        super(QualityCheck, retry).write({'quality_recheck_of_id': check.id})
        self.assertEqual(retry.quality_recheck_of_id, check)
        self.assertEqual(retry.automatic_sample_lot_id, original_lot)
        self.assertEqual(len(retry.sample_ids), 5)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')
        with self.assertRaises(UserError):
            retry.write({'lot_id': False})
        self._pass_quarantine_check(retry)
        self.assertEqual(check.quality_state, 'fail')
        self.assertEqual(check.sample_ids[0].visual_result, 'no')
        self.assertEqual(production.quality_quarantine_status, 'pass')
        release = production.move_finished_ids.quality_release_move_ids
        self.assertEqual(release.location_dest_id, stock)
        self.assertEqual(release.state, 'done')

    def test_new_rechecks_cannot_be_created_or_linked(self):
        production, check, quarantine, _stock = self._fail_held_production()
        checks = self.env['quality.check']
        with self.assertRaises(UserError):
            check.action_open_quality_recheck()
        with self.assertRaises(AccessError):
            checks.with_context(quality_vataga_recheck=True).create({
                'point_id': check.point_id.id, 'quality_recheck_of_id': check.id,
            })
        with self.assertRaises(AccessError):
            check.write({'quality_recheck_ids': [Command.create({'point_id': check.point_id.id})]})

        ordinary_check = checks.with_context(
            default_quality_recheck_of_id=check.id,
            default_quality_recheck_ids=[Command.link(check.id)],
        ).create({
            'point_id': check.point_id.id, 'team_id': check.team_id.id,
        })
        self.assertFalse(ordinary_check.quality_recheck_of_id)
        self.assertFalse(ordinary_check.quality_recheck_ids)
        self.assertFalse(check.quality_recheck_ids)
        self.assertEqual(check.quality_state, 'fail')
        self.assertEqual(production.quality_quarantine_status, 'fail')
        self.assertEqual(production.move_finished_ids.location_dest_id, quarantine)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')

    def _board_alert_for_held_batch(self, check, decision):
        for group in ('quality_vataga.group_quality_board_approval', 'stock.group_stock_user', 'mrp.group_mrp_user'):
            if not self.env.user.has_group(group):
                self.env.user.groups_id = [Command.link(self.env.ref(group).id)]
        return self.env['quality.alert'].create({
            'check_id': check.id, 'team_id': check.team_id.id,
            'product_id': check.production_id.product_id.id, 'company_id': check.company_id.id,
            'decision_type': decision, 'approval_user_id': self.env.uid,
            'decision_reason': 'Рішення за результатами випробування партії',
        })

    def test_board_acceptance_is_approved_exactly_once_and_does_not_rewrite_qc(self):
        production, check, quarantine, stock = self._fail_held_production()
        self.assertFalse(check.quality_recheck_ids)
        alert = self._board_alert_for_held_batch(check, 'accept_as_is')
        self.assertTrue(alert.quality_failure_snapshot)
        with self.assertRaises(AccessError):
            alert.action_execute_board_quarantine()
        alert.action_send_for_board_approval()
        with self.assertRaises(UserError):
            alert.write({'decision_type': 'scrap'})
        alert.action_approve_technical_board()
        self.assertEqual(alert.board_quantity, 5)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')
        alert.action_execute_board_quarantine()
        execution_date = alert.board_executed_at
        alert.action_execute_board_quarantine()
        release = production.move_finished_ids.quality_release_move_ids
        self.assertEqual(alert.board_executed_at, execution_date)
        self.assertEqual(release.location_dest_id, stock)
        self.assertEqual(release.location_id, quarantine)
        self.assertEqual(release.quantity, 5)
        self.assertEqual(alert.board_transfer_id, release.picking_id)
        self.assertEqual(production.quality_quarantine_status, 'accepted')
        self.assertEqual(check.quality_state, 'fail')

    def test_board_scrap_uses_standard_operation_and_keeps_produced_quantity(self):
        production, check, quarantine, stock = self._fail_held_production()
        alert = self._board_alert_for_held_batch(check, 'scrap')
        alert.action_send_for_board_approval()
        alert.action_approve_technical_board()
        alert.action_execute_board_quarantine()
        scrap = alert.board_scrap_id
        alert.action_execute_board_quarantine()
        self.assertEqual(alert.board_scrap_id, scrap)
        self.assertEqual(scrap.state, 'done')
        self.assertEqual(scrap.location_id, quarantine)
        self.assertEqual(scrap.lot_id, production.lot_producing_id)
        self.assertEqual(scrap.production_id, production)
        self.assertEqual(scrap.scrap_qty, 5)
        self.assertEqual(production.qty_produced, 5)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'cancel')
        self.assertFalse(self.env['stock.quant']._get_available_quantity(production.product_id, stock))

    def test_board_full_control_cannot_exceed_batch_and_supplier_return_stays_held(self):
        production, check, _quarantine, _stock = self._fail_held_production()
        alert = self._board_alert_for_held_batch(check, 'full_control')
        lines = self.env['quality.alert.full.control.line']
        lines.create({'alert_id': alert.id, 'checked_qty': 3, 'good_qty': 2, 'bad_qty': 1})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            lines.create({'alert_id': alert.id, 'checked_qty': 3, 'good_qty': 3, 'bad_qty': 0})
        alert.action_send_for_board_approval()
        alert.action_approve_technical_board()
        alert = self._board_alert_for_held_batch(check, 'return_supplier')
        alert.action_send_for_board_approval()
        alert.action_approve_technical_board()
        with self.assertRaisesRegex(UserError, 'не має підтвердженого надходження'):
            alert.action_execute_board_quarantine()
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')

    def test_board_unbuild_requires_original_consumed_components(self):
        production, check, _quarantine, _stock = self._fail_held_production()
        alert = self._board_alert_for_held_batch(check, 'unbuild')
        with self.assertRaisesRegex(UserError, 'керовану заявку D'):
            alert.action_send_for_board_approval()
        self.assertFalse(alert.board_unbuild_id)
        self.assertFalse(alert.board_executed_at)
        self.assertEqual(production.move_finished_ids.quality_release_move_ids.state, 'draft')

    def test_uncontrolled_production_keeps_its_original_destination(self):
        production, _check, _quarantine, stock = self._create_quarantine_order(controlled=False)
        production.button_mark_done()
        self.assertEqual(production.state, 'done')
        self.assertFalse(production.quality_quarantine_status)
        self.assertEqual(production.move_finished_ids.location_dest_id, stock)
        self.assertFalse(production.move_finished_ids.quality_release_move_ids)

    def test_quarantine_cannot_defer_required_production_registration(self):
        production, check, _quarantine, _stock = self._create_quarantine_order()
        registration_type = self.env['quality.point.test_type'].search([
            ('technical_name', '=', 'register_production'),
        ], limit=1)
        registration = self.env['quality.check'].create({
            'production_id': production.id, 'workorder_id': check.workorder_id.id,
            'test_type_id': registration_type.id, 'team_id': check.team_id.id,
            'product_id': production.product_id.id,
        })
        self.assertTrue(check.quality_quarantine_deferred)
        self.assertFalse(registration.quality_quarantine_deferred)
        with self.assertRaises(UserError), self.cr.savepoint():
            check.workorder_id.pre_record_production()
        with self.assertRaises(UserError), self.cr.savepoint():
            production.button_mark_done()
        self.assertEqual(registration.quality_state, 'none')
        self.assertFalse(production.move_finished_ids.quality_release_move_ids)

    def test_visual_only_no_result_blocks_pass_but_allows_fail(self):
        point = self._create_visual_only_point(
            'Невдалий візуальний контроль',
        )
        check = self._create_check_for_point(point)
        sample = self._add_sample(check)

        check.update_measurement_visual_result(sample.id, 'no')

        self.assertEqual(sample.sample_result, 'fail')
        self.assertTrue(sample.is_complete)
        self.assertTrue(sample.has_failure)
        self.assertTrue(check.measurement_matrix_has_failure)
        self.assertFalse(check.can_pass_measurement_check)
        with self.assertRaisesRegex(
            ValidationError,
            'Доступний лише результат',
        ):
            check.do_pass()
        check.do_fail()
        self.assertEqual(check.quality_state, 'fail')

    def test_all_visual_only_samples_must_pass(self):
        point = self._create_visual_only_point(
            'Груповий візуальний контроль',
        )
        check = self._create_check_for_point(point)
        check.add_measurement_samples(3)
        first_sample = check.sample_ids.filtered(
            lambda sample: sample.sample_number == 1,
        )
        check.update_measurement_visual_result(first_sample.id, 'yes')

        self.assertFalse(check.measurement_matrix_complete)
        self.assertFalse(check.can_pass_measurement_check)
        for sample in check.sample_ids - first_sample:
            check.update_measurement_visual_result(sample.id, 'yes')

        self.assertTrue(check.measurement_matrix_complete)
        self.assertTrue(check.can_pass_measurement_check)

    def test_visual_only_empty_tail_can_be_removed(self):
        point = self._create_visual_only_point(
            'Видалення порожніх візуальних зразків',
        )
        check = self._create_check_for_point(point)
        check.add_measurement_samples(3)

        matrix_data = check.remove_measurement_samples(2)

        self.assertEqual(check.sample_ids.mapped('sample_number'), [1])
        self.assertEqual(len(matrix_data['samples']), 1)
        self.assertFalse(check.sample_ids.measurement_value_ids)

    def test_visual_only_snapshot_is_immutable_after_completion(self):
        point = self._create_visual_only_point(
            'Історичний візуальний контроль',
        )
        check = self._create_check_for_point(point)
        check.do_fail()

        point.visual_sample_control_required = False
        check.invalidate_recordset(['measurement_matrix_required'])

        self.assertEqual(check.quality_state, 'fail')
        self.assertTrue(check.measurement_matrix_required)
        self.assertFalse(check.measurement_column_ids)
        self.assertFalse(check.sample_ids)

    def test_existing_unfinished_visual_only_check_can_be_initialized(self):
        point = self._create_visual_only_point(
            'Legacy візуальний контроль',
            required=False,
        )
        check = self._create_check_for_point(point)
        point.visual_sample_control_required = True

        self.assertTrue(check.can_initialize_measurement_matrix)
        check.action_initialize_measurement_matrix()

        self.assertTrue(check.measurement_matrix_required)
        self.assertFalse(check.measurement_column_ids)
        self.assertFalse(check.equipment_selection_ids)
        self.assertFalse(check.sample_ids)

    def test_visual_only_post_migration_is_idempotent(self):
        point = self._create_visual_only_point(
            'Міграція візуального контролю',
            required=False,
        )
        check = self._create_check_for_point(point)
        point.visual_sample_control_required = True

        self._run_post_migration('17.0.2.17', '17.0.2.16')
        self._run_post_migration('17.0.2.17', '17.0.2.16')

        self.assertTrue(check.measurement_matrix_required)
        self.assertFalse(check.measurement_column_ids)
        self.assertFalse(check.equipment_selection_ids)
        self.assertFalse(check.sample_ids)

    def test_post_migration_marks_existing_structured_matrix_required(self):
        check = self._create_check()
        column_ids = check.measurement_column_ids.ids
        selection_ids = check.equipment_selection_ids.ids
        self.cr.execute(
            """
            UPDATE quality_check
               SET measurement_matrix_required = FALSE
             WHERE id = %s
            """,
            [check.id],
        )
        check.invalidate_recordset(['measurement_matrix_required'])

        self._run_post_migration('17.0.2.17', '17.0.2.16')

        self.assertTrue(check.measurement_matrix_required)
        self.assertEqual(check.measurement_column_ids.ids, column_ids)
        self.assertEqual(check.equipment_selection_ids.ids, selection_ids)

    def test_check_creation_takes_immutable_snapshot(self):
        check = self._create_check()

        self.assertTrue(check.measurement_matrix_required)
        self.assertEqual(len(check.measurement_column_ids), 3)
        self.assertEqual(len(check.equipment_selection_ids), 1)
        self.assertEqual(
            check.equipment_selection_ids.allowed_equipment_category_ids,
            self.category | self.alternative_category,
        )
        self.assertFalse(check.sample_ids)
        numeric_column = check.measurement_column_ids.filtered(
            lambda column: column.parameter_type == 'numeric',
        )
        expected_category_ids = sorted([
            self.category.id,
            self.alternative_category.id,
        ])
        expected_category_key = ','.join(
            str(category_id)
            for category_id in expected_category_ids
        )
        expected_category_names = (
            'Мультиметри (тест), '
            'Струмовимірювальні кліщі (тест)'
        )
        for column in check.measurement_column_ids:
            self.assertEqual(
                column.equipment_category_ids,
                self.category | self.alternative_category,
            )
            self.assertEqual(
                column.category_set_key,
                expected_category_key,
            )
            self.assertEqual(
                column.equipment_category_names_snapshot,
                expected_category_names,
            )
        self.assertTrue(numeric_column.has_min_tolerance)
        self.assertEqual(numeric_column.min_tolerance, 0.0)
        self.assertEqual(numeric_column.max_tolerance, 10.0)

        self.numeric_line.write({'max_tolerance_input': '5'})
        self.numeric_line.write({
            'equipment_category_ids': [
                Command.set(self.category.ids),
            ],
        })
        self.numeric_parameter.write({
            'name': 'Перейменована напруга',
            'unit': 'мВ',
        })
        self.category.name = 'Перейменовані мультиметри'
        self.alternative_category.name = 'Перейменовані кліщі'

        self.assertEqual(numeric_column.parameter_name, 'Напруга')
        self.assertEqual(numeric_column.parameter_unit, 'В')
        self.assertEqual(numeric_column.max_tolerance, 10.0)
        self.assertEqual(
            sorted(numeric_column.equipment_category_ids.ids),
            expected_category_ids,
        )
        self.assertEqual(
            numeric_column.category_set_key,
            expected_category_key,
        )
        self.assertEqual(
            numeric_column.equipment_category_names_snapshot,
            expected_category_names,
        )

    def test_no_equipment_category_keeps_column_without_selection(self):
        point, line = self._create_boolean_point(
            'Самостійна перевірка без ЗВТ',
            self.no_equipment_category,
        )

        check = self._create_check_for_point(point)

        self.assertEqual(len(check.measurement_column_ids), 1)
        self.assertEqual(check.measurement_column_ids.source_line_id, line)
        self.assertFalse(check.equipment_selection_ids)
        self.assertFalse(self.env[
            'quality.check.equipment.selection'
        ].search([('quality_check_id', '=', check.id)]))

    def test_no_equipment_check_passes_without_selection(self):
        point, _line = self._create_boolean_point(
            'Успішна самостійна перевірка',
            self.no_equipment_category,
        )
        check = self._create_check_for_point(point)
        sample = self._add_sample(check)
        check.update_measurement_visual_result(sample.id, 'yes')
        check.update_measurement_value(
            sample.measurement_value_ids.id,
            {'boolean_value': 'yes'},
        )

        self.assertTrue(check.equipment_selection_complete)
        self.assertTrue(check.can_pass_measurement_check)
        check.do_pass()
        self.assertEqual(check.quality_state, 'pass')

    def test_existing_no_equipment_selection_is_ignored_while_open(self):
        self.no_equipment_category.requires_equipment_selection = True
        point, _line = self._create_boolean_point(
            'Legacy selection без обладнання',
            self.no_equipment_category,
        )
        check = self._create_check_for_point(point)
        technical_selection = self.env[
            'quality.check.equipment.selection'
        ].search([('quality_check_id', '=', check.id)])
        self.assertTrue(technical_selection)

        self.no_equipment_category.requires_equipment_selection = False
        technical_selection.invalidate_recordset()
        check.invalidate_recordset([
            'equipment_selection_ids',
            'equipment_selection_complete',
            'can_pass_measurement_check',
        ])

        self.assertFalse(technical_selection.requires_equipment_selection)
        self.assertFalse(check.equipment_selection_ids)
        self.assertTrue(check.equipment_selection_complete)

    def test_mixed_categories_require_only_regular_equipment(self):
        point, _line = self._create_boolean_point(
            'Змішаний набір категорій',
            self.category | self.no_equipment_category,
        )

        check = self._create_check_for_point(point)
        selection = check.equipment_selection_ids
        column = check.measurement_column_ids

        self.assertEqual(
            column.equipment_category_ids,
            self.category | self.no_equipment_category,
        )
        self.assertEqual(
            selection.allowed_equipment_category_ids,
            self.category,
        )
        self.assertEqual(
            selection.required_equipment_category_ids,
            self.category,
        )
        with self.cr.savepoint(), self.assertRaises(ValidationError):
            selection.write({
                'equipment_ids': [Command.set(
                    self.no_equipment_category_equipment.ids,
                )],
            })
        selection.invalidate_recordset(['equipment_ids', 'equipment_id'])

        selection.equipment_ids = [Command.set(self.equipment.ids)]
        self.assertTrue(check.equipment_selection_complete)

    def test_completed_equipment_snapshot_is_not_changed_by_category_flag(self):
        check = self._create_check()
        selection = check.equipment_selection_ids
        selection.equipment_ids = [Command.set(self.equipment.ids)]
        check.do_fail()
        expected_snapshot = selection.equipment_display_list_snapshot
        expected_equipment = selection.equipment_ids
        self._run_post_migration('17.0.2.15', '17.0.2.14')

        (self.category | self.alternative_category).write({
            'requires_equipment_selection': False,
        })
        selection.invalidate_recordset()
        check.invalidate_recordset(['equipment_selection_ids'])

        self.assertTrue(selection.requires_equipment_selection)
        self.assertEqual(check.equipment_selection_ids, selection)
        self.assertEqual(selection.equipment_ids, expected_equipment)
        self.assertEqual(
            selection.equipment_display_list_snapshot,
            expected_snapshot,
        )

    def test_regular_category_still_requires_equipment(self):
        point, _line = self._create_boolean_point(
            'Звичайна категорія потребує ЗВТ',
            self.category,
        )

        check = self._create_check_for_point(point)

        self.assertEqual(len(check.equipment_selection_ids), 1)
        self.assertFalse(check.equipment_selection_complete)
        with self.assertRaisesRegex(
            ValidationError,
            'Оберіть щонайменше один допустимий прилад',
        ):
            check._validate_measurement_can_pass()

    def test_migration_marks_normalized_target_category_idempotently(self):
        target_category = self.env[
            'maintenance.equipment.category'
        ].create({
            'name': '  Тестування   справності  ',
        })
        untouched_category = self.env[
            'maintenance.equipment.category'
        ].create({
            'name': 'Тестування справності інше',
        })

        self._run_post_migration('17.0.2.15', '17.0.2.14')
        self._run_post_migration('17.0.2.15', '17.0.2.14')

        self.assertFalse(target_category.requires_equipment_selection)
        self.assertTrue(untouched_category.requires_equipment_selection)

    def test_add_samples_creates_one_cell_per_column(self):
        check = self._create_check()
        matrix_data = check.add_measurement_samples(2)

        self.assertEqual(check.sample_ids.mapped('sample_number'), [1, 2])
        self.assertEqual(
            len(check.sample_ids.measurement_value_ids),
            6,
        )
        self.assertEqual(len(matrix_data['samples']), 2)

    def test_add_samples_rejects_invalid_count(self):
        check = self._create_check()

        for invalid_count in (1.5, 'abc', 0, -1, True):
            with self.subTest(count=invalid_count), self.assertRaises(
                ValidationError,
            ):
                check.add_measurement_samples(invalid_count)

        self.assertFalse(check.sample_ids)

    def test_remove_samples_deletes_empty_tail_and_reuses_numbers(self):
        check = self._create_check()
        check.add_measurement_samples(3)
        samples_to_remove = check.sample_ids.filtered(
            lambda sample: sample.sample_number in (2, 3),
        )
        removed_sample_ids = samples_to_remove.ids
        removed_value_ids = samples_to_remove.measurement_value_ids.ids

        matrix_data = check.remove_measurement_samples(2)

        remaining_samples = self.env['quality.check.sample'].search([
            ('quality_check_id', '=', check.id),
        ])
        self.assertEqual(remaining_samples.mapped('sample_number'), [1])
        self.assertFalse(
            self.env['quality.check.sample'].browse(
                removed_sample_ids,
            ).exists(),
        )
        self.assertFalse(
            self.env['quality.check.measurement.value'].browse(
                removed_value_ids,
            ).exists(),
        )
        self.assertEqual(
            [sample['sample_number'] for sample in matrix_data['samples']],
            [1],
        )

        check.add_measurement_samples(2)
        self.assertEqual(
            self.env['quality.check.sample'].search([
                ('quality_check_id', '=', check.id),
            ]).mapped('sample_number'),
            [1, 2, 3],
        )

    def test_remove_samples_rejects_invalid_or_excessive_count(self):
        check = self._create_check()
        check.add_measurement_samples(2)

        for invalid_count in (1.5, '1', 0, -1, True):
            with self.subTest(count=invalid_count), self.assertRaises(
                ValidationError,
            ):
                check.remove_measurement_samples(invalid_count)

        with self.assertRaisesRegex(
            ValidationError,
            'Неможливо прибрати 3 зразків',
        ):
            check.remove_measurement_samples(3)
        self.assertEqual(check.sample_ids.mapped('sample_number'), [1, 2])

    def test_remove_samples_is_atomic_when_tail_contains_results(self):
        check = self._create_check()
        check.add_measurement_samples(3)
        second_sample = check.sample_ids.filtered(
            lambda sample: sample.sample_number == 2,
        )
        check.update_measurement_visual_result(second_sample.id, 'yes')

        with self.assertRaisesRegex(
            UserError,
            'зразок №2 вже містить введені результати',
        ):
            check.remove_measurement_samples(2)

        self.assertEqual(check.sample_ids.mapped('sample_number'), [1, 2, 3])

    def test_remove_samples_is_blocked_after_check_completion(self):
        check = self._create_check()
        check.add_measurement_samples(1)
        self.cr.execute(
            """
            UPDATE quality_check
               SET quality_state = 'fail'
             WHERE id = %s
            """,
            [check.id],
        )
        check.invalidate_recordset(['quality_state'])

        with self.assertRaisesRegex(
            UserError,
            'Не можна видаляти зразки завершеної перевірки',
        ):
            check.remove_measurement_samples(1)
        self.assertEqual(check.sample_ids.mapped('sample_number'), [1])

    def test_complete_passing_matrix_allows_pass(self):
        check = self._create_check()
        check.equipment_selection_ids.equipment_ids = [
            Command.set(self.equipment.ids),
        ]
        sample = self._add_sample(check)
        check.update_measurement_visual_result(sample.id, 'yes')

        numeric_value = sample.measurement_value_ids.filtered(
            lambda value: value.parameter_type == 'numeric',
        )
        boolean_value = sample.measurement_value_ids.filtered(
            lambda value: value.parameter_type == 'boolean',
        )
        string_value = sample.measurement_value_ids.filtered(
            lambda value: value.parameter_type == 'string',
        )
        check.update_measurement_value(
            numeric_value.id,
            {'numeric_input': '0'},
        )
        check.update_measurement_value(
            boolean_value.id,
            {'boolean_value': 'yes'},
        )
        check.update_measurement_value(
            string_value.id,
            {
                'string_value': 'Світиться',
                'manual_result': 'pass',
            },
        )

        self.assertEqual(sample.sample_result, 'pass')
        self.assertTrue(check.measurement_matrix_complete)
        self.assertFalse(check.measurement_matrix_has_failure)
        self.assertTrue(check.equipment_selection_complete)
        self.assertTrue(check.can_pass_measurement_check)
        check._validate_measurement_can_pass()

    def test_failure_blocks_pass_but_keeps_failure_available(self):
        check = self._create_check()
        check.equipment_selection_ids.equipment_ids = [
            Command.set(self.equipment.ids),
        ]
        sample = self._add_sample(check)
        check.update_measurement_visual_result(sample.id, 'yes')
        numeric_value = sample.measurement_value_ids.filtered(
            lambda value: value.parameter_type == 'numeric',
        )
        check.update_measurement_value(
            numeric_value.id,
            {'numeric_input': '11'},
        )

        self.assertEqual(numeric_value.result, 'fail')
        self.assertEqual(sample.sample_result, 'fail')
        self.assertTrue(check.measurement_matrix_has_failure)
        with self.assertRaisesRegex(
            ValidationError,
            'Доступний лише результат',
        ):
            check._validate_measurement_can_pass()

    def test_missing_equipment_has_specific_pass_error(self):
        check = self._create_check()
        self._add_sample(check)

        with self.assertRaisesRegex(
            ValidationError,
            'Оберіть щонайменше один допустимий прилад',
        ):
            check._validate_measurement_can_pass()

    def test_equipment_must_match_snapshot_category(self):
        check = self._create_check()
        with self.assertRaises(ValidationError):
            check.equipment_selection_ids.write({
                'equipment_ids': [
                    Command.set(self.other_equipment.ids),
                ],
            })

    def test_selected_equipment_is_snapshotted_for_history(self):
        check = self._create_check()
        selection = check.equipment_selection_ids
        selection.equipment_ids = [Command.set(self.equipment.ids)]

        check._snapshot_selected_equipment()

        self.assertEqual(
            selection.equipment_name_snapshot,
            'Цифровий мультиметр',
        )
        self.assertEqual(
            selection.equipment_number_snapshot,
            'DMM-0002',
        )
        self.assertEqual(
            selection.equipment_number_label_snapshot,
            'Серійний номер',
        )
        self.assertEqual(
            selection.equipment_display_snapshot,
            '[DMM-0002] Цифровий мультиметр',
        )
        self.assertEqual(
            selection.equipment_display_list_snapshot,
            '[DMM-0002] Цифровий мультиметр',
        )

    def test_multiple_equipment_from_one_allowed_category_is_complete(self):
        check = self._create_check()
        selection = check.equipment_selection_ids

        selection.equipment_ids = [Command.set([
            self.equipment.id,
            self.second_equipment.id,
        ])]

        self.assertTrue(check.equipment_selection_complete)
        self.assertEqual(selection.equipment_id, self.equipment)

    def test_equipment_multiselect_onchange_handles_virtual_records(self):
        equipment_ids = [
            self.second_equipment.id,
            self.equipment.id,
        ]
        selection = self.env[
            'quality.check.equipment.selection'
        ].new({
            'equipment_ids': [
                Command.set(equipment_ids),
            ],
        })

        selection._onchange_equipment_ids()

        self.assertEqual(len(selection.equipment_ids), 2)
        self.assertEqual(
            sorted(
                selection._get_persisted_record_id(equipment)
                for equipment in selection.equipment_ids
            ),
            sorted(equipment_ids),
        )
        self.assertEqual(
            selection._get_persisted_record_id(selection.equipment_id),
            min(equipment_ids),
        )

    def test_equipment_from_alternative_categories_is_complete(self):
        check = self._create_check()

        check.equipment_selection_ids.equipment_ids = [Command.set([
            self.equipment.id,
            self.alternative_equipment.id,
        ])]

        self.assertTrue(check.equipment_selection_complete)

    def test_same_category_set_creates_one_multiselect_row(self):
        point = self._create_quality_point(
            'Тестове групування наборів категорій',
        )
        line_model = self.env['quality.control.parameter.line']
        shared_categories = [
            self.category.id,
            self.alternative_category.id,
        ]
        lines = line_model.create([
            {
                'quality_point_id': point.id,
                'sequence': 10,
                'control_type': 'instrumental',
                'equipment_category_ids': [
                    Command.set(shared_categories),
                ],
                'parameter_id': self.numeric_parameter.id,
            },
            {
                'quality_point_id': point.id,
                'sequence': 20,
                'control_type': 'functional',
                'equipment_category_ids': [
                    Command.set(list(reversed(shared_categories))),
                ],
                'parameter_id': self.boolean_parameter.id,
                'text_norm': 'Так',
            },
            {
                'quality_point_id': point.id,
                'sequence': 30,
                'control_type': 'functional',
                'equipment_category_ids': [
                    Command.set(self.category.ids),
                ],
                'parameter_id': self.string_parameter.id,
                'text_norm': 'Працює',
            },
        ])
        check = self.env['quality.check'].create({
            'point_id': point.id,
            'team_id': point.team_id.id,
            'test_type_id': point.test_type_id.id,
        })

        self.assertEqual(len(check.measurement_column_ids), 3)
        self.assertEqual(len(check.equipment_selection_ids), 2)
        self.assertEqual(
            set(check.equipment_selection_ids.mapped('category_set_key')),
            {
                str(self.category.id),
                ','.join(str(category_id) for category_id in sorted(
                    shared_categories,
                )),
            },
        )
        shared_columns = check.measurement_column_ids.filtered(
            lambda column: column.source_line_id in lines[:2],
        )
        single_column = check.measurement_column_ids.filtered(
            lambda column: column.source_line_id == lines[2],
        )
        shared_key = ','.join(
            str(category_id)
            for category_id in sorted(shared_categories)
        )
        self.assertEqual(len(shared_columns), 2)
        self.assertEqual(len(single_column), 1)
        self.assertTrue(
            all(
                column.equipment_category_id == self.category
                for column in shared_columns | single_column
            ),
        )
        self.assertEqual(
            set(shared_columns.mapped('category_set_key')),
            {shared_key},
        )
        self.assertEqual(
            shared_columns[0].equipment_category_ids,
            self.category | self.alternative_category,
        )
        self.assertEqual(
            single_column.category_set_key,
            str(self.category.id),
        )
        self.assertEqual(
            single_column.equipment_category_ids,
            self.category,
        )

    def test_legacy_measurement_column_category_snapshot_is_backfilled(self):
        check = self._create_check()
        column = check.measurement_column_ids[0]
        legacy_category = column.equipment_category_id
        legacy_category_name = column.equipment_category_name
        self.cr.execute(
            """
            DELETE FROM quality_check_measurement_column_category_rel
             WHERE measurement_column_id = %s
            """,
            [column.id],
        )
        self.cr.execute(
            """
            UPDATE quality_check_measurement_column
               SET equipment_category_names_snapshot = NULL,
                   category_set_key = NULL
             WHERE id = %s
            """,
            [column.id],
        )
        column.invalidate_recordset([
            'equipment_category_ids',
            'equipment_category_names_snapshot',
            'category_set_key',
        ])

        self._run_post_migration('17.0.2.10', '17.0.2.9')
        self._run_post_migration('17.0.2.10', '17.0.2.9')
        column.invalidate_recordset([
            'equipment_category_ids',
            'equipment_category_names_snapshot',
            'category_set_key',
        ])

        self.assertEqual(
            column.equipment_category_ids,
            legacy_category,
        )
        self.assertEqual(
            column.equipment_category_names_snapshot,
            legacy_category_name,
        )
        self.assertEqual(
            column.category_set_key,
            str(legacy_category.id),
        )

    def test_full_column_category_snapshot_is_restored_from_selection(self):
        check = self._create_check()
        column = check.measurement_column_ids[0]
        selection = check.equipment_selection_ids
        expected_categories = selection.allowed_equipment_category_ids
        expected_key = selection.category_set_key
        expected_names = selection.equipment_category_names_snapshot
        legacy_category = column.equipment_category_id
        self.cr.execute(
            """
            DELETE FROM quality_check_measurement_column_category_rel
             WHERE measurement_column_id = %s
            """,
            [column.id],
        )
        self.cr.execute(
            """
            INSERT INTO quality_check_measurement_column_category_rel (
                measurement_column_id,
                equipment_category_id
            )
            VALUES (%s, %s)
            """,
            [column.id, legacy_category.id],
        )
        self.cr.execute(
            """
            UPDATE quality_check_measurement_column
               SET equipment_category_names_snapshot =
                       equipment_category_name,
                   category_set_key = equipment_category_id::text
             WHERE id = %s
            """,
            [column.id],
        )
        column.invalidate_recordset([
            'equipment_category_ids',
            'equipment_category_names_snapshot',
            'category_set_key',
        ])

        self._run_post_migration('17.0.2.11', '17.0.2.10')
        self._run_post_migration('17.0.2.11', '17.0.2.10')
        column.invalidate_recordset([
            'equipment_category_ids',
            'equipment_category_names_snapshot',
            'category_set_key',
        ])

        self.assertEqual(
            column.equipment_category_ids,
            expected_categories,
        )
        self.assertEqual(column.category_set_key, expected_key)
        self.assertEqual(
            column.equipment_category_names_snapshot,
            expected_names,
        )
        self.assertEqual(column.equipment_category_id, legacy_category)

    def test_column_category_fallback_is_untouched_without_selection_match(
        self,
    ):
        check = self._create_check()
        column = check.measurement_column_ids.filtered(
            lambda record: record.source_line_id == self.numeric_line,
        )
        legacy_category = column.equipment_category_id
        legacy_category_name = column.equipment_category_name
        self.numeric_line.write({
            'equipment_category_ids': [
                Command.set(self.category.ids),
            ],
        })
        self.cr.execute(
            """
            DELETE FROM quality_check_measurement_column_category_rel
             WHERE measurement_column_id = %s
            """,
            [column.id],
        )
        self.cr.execute(
            """
            INSERT INTO quality_check_measurement_column_category_rel (
                measurement_column_id,
                equipment_category_id
            )
            VALUES (%s, %s)
            """,
            [column.id, legacy_category.id],
        )
        self.cr.execute(
            """
            UPDATE quality_check_measurement_column
               SET equipment_category_names_snapshot =
                       equipment_category_name,
                   category_set_key = equipment_category_id::text
             WHERE id = %s
            """,
            [column.id],
        )
        column.invalidate_recordset([
            'equipment_category_ids',
            'equipment_category_names_snapshot',
            'category_set_key',
        ])

        self._run_post_migration('17.0.2.11', '17.0.2.10')
        column.invalidate_recordset([
            'equipment_category_ids',
            'equipment_category_names_snapshot',
            'category_set_key',
        ])

        self.assertEqual(
            column.equipment_category_ids,
            legacy_category,
        )
        self.assertEqual(
            column.equipment_category_names_snapshot,
            legacy_category_name,
        )
        self.assertEqual(
            column.category_set_key,
            str(legacy_category.id),
        )

    def test_category_set_key_is_unique_per_check(self):
        check = self._create_check()
        selection = check.equipment_selection_ids

        with self.cr.savepoint(), self.assertRaises(IntegrityError):
            self.env[
                'quality.check.equipment.selection'
            ].with_context(
                quality_vataga_snapshot_initialization=True,
            ).create({
                'quality_check_id': check.id,
                'sequence': 99,
                'equipment_category_id': self.category.id,
                'equipment_category_name': self.category.display_name,
                'allowed_equipment_category_ids': [
                    Command.set(
                        selection.allowed_equipment_category_ids.ids,
                    ),
                ],
                'equipment_category_names_snapshot':
                    selection.equipment_category_names_snapshot,
                'category_set_key': selection.category_set_key,
            })

    def test_public_write_cannot_change_selection_structure(self):
        selection = self._create_check().equipment_selection_ids

        for values in (
            {'equipment_id': self.equipment.id},
            {'category_set_key': str(self.other_category.id)},
            {
                'allowed_equipment_category_ids': [
                    Command.set(self.other_category.ids),
                ],
            },
        ):
            with self.subTest(values=values), self.assertRaises(UserError):
                selection.write(values)

    def test_completed_check_rejects_equipment_changes(self):
        check = self._create_check()
        selection = check.equipment_selection_ids
        selection.equipment_ids = [Command.set(self.equipment.ids)]
        check.do_fail()

        with self.assertRaises(UserError):
            selection.write({
                'equipment_ids': [
                    Command.set(self.second_equipment.ids),
                ],
            })

    def test_multiple_equipment_snapshot_is_immutable(self):
        check = self._create_check()
        selection = check.equipment_selection_ids
        selection.equipment_ids = [Command.set([
            self.equipment.id,
            self.alternative_equipment.id,
        ])]

        check.do_fail()
        expected_snapshot = (
            '[DMM-0002] Цифровий мультиметр\n'
            '[CLAMP-0002] Струмовимірювальні кліщі'
        )
        self.assertEqual(
            selection.equipment_display_list_snapshot,
            expected_snapshot,
        )

        self.equipment.name = 'Перейменований мультиметр'
        self.equipment.serial_no = 'DMM-CHANGED'
        self.equipment.category_id = self.other_category
        self.alternative_equipment.name = 'Перейменовані кліщі'
        self.alternative_equipment.serial_no = 'CLAMP-CHANGED'
        self.alternative_equipment.category_id = self.other_category

        self.assertEqual(
            selection.equipment_display_list_snapshot,
            expected_snapshot,
        )

    def test_legacy_equipment_is_migrated_to_multiselect(self):
        check = self._create_check()
        selection = check.equipment_selection_ids
        selection._write_equipment_snapshot({
            'equipment_name_snapshot': self.equipment.name,
            'equipment_number_snapshot': 'DMM-0002',
            'equipment_number_label_snapshot': 'Серійний номер',
        })
        self.cr.execute(
            """
            UPDATE quality_check_equipment_selection
               SET equipment_id = %s,
                   equipment_display_list_snapshot = NULL
             WHERE id = %s
            """,
            [self.equipment.id, selection.id],
        )
        self.cr.execute(
            """
            DELETE FROM quality_check_equipment_selection_equipment_rel
             WHERE selection_id = %s
            """,
            [selection.id],
        )
        self.cr.execute(
            """
            DELETE FROM quality_check_equipment_selection_category_rel
             WHERE selection_id = %s
            """,
            [selection.id],
        )
        self.cr.execute(
            """
            UPDATE quality_check
               SET quality_state = 'fail'
             WHERE id = %s
            """,
            [check.id],
        )
        selection.invalidate_recordset()
        check.invalidate_recordset()

        self.env[
            'quality.check.equipment.selection'
        ]._migrate_legacy_equipment_data()
        self.env[
            'quality.check.equipment.selection'
        ]._migrate_legacy_equipment_data()

        self.assertEqual(selection.equipment_ids, self.equipment)
        self.assertEqual(
            selection.allowed_equipment_category_ids,
            self.category,
        )
        self.assertEqual(
            selection.equipment_display_list_snapshot,
            '[DMM-0002] Цифровий мультиметр',
        )

    def test_serial_number_is_not_labeled_as_inventory_number(self):
        parameter = self.env['ir.config_parameter'].sudo()
        key = 'quality_vataga.equipment_inventory_field'
        original_value = parameter.get_param(key)
        try:
            parameter.set_param(key, 'serial_no')
            self.assertEqual(
                self.equipment._quality_vataga_get_equipment_number(),
                ('DMM-0002', 'Серійний номер'),
            )
        finally:
            parameter.set_param(key, original_value or False)

    def test_relation_cannot_be_used_as_equipment_number(self):
        parameter = self.env['ir.config_parameter'].sudo()
        key = 'quality_vataga.equipment_inventory_field'
        original_value = parameter.get_param(key)
        try:
            parameter.set_param(key, 'category_id')
            self.assertEqual(
                self.equipment._quality_vataga_get_equipment_number(),
                ('DMM-0002', 'Серійний номер'),
            )
        finally:
            parameter.set_param(key, original_value or False)

    def test_duplicate_samples_and_cells_are_rejected(self):
        check = self._create_check()
        sample = self._add_sample(check)
        with self.cr.savepoint(), self.assertRaises(IntegrityError):
            self.env['quality.check.sample'].with_context(
                quality_vataga_sample_initialization=True,
            ).create({
                'quality_check_id': check.id,
                'sample_number': sample.sample_number,
            })

        value = sample.measurement_value_ids[0]
        with self.cr.savepoint(), self.assertRaises(IntegrityError):
            self.env['quality.check.measurement.value'].with_context(
                quality_vataga_matrix_initialization=True,
            ).create({
                'quality_check_id': check.id,
                'sample_id': sample.id,
                'column_id': value.column_id.id,
            })


    def test_shop_floor_native_register_step_does_not_require_its_own_matrix(self):
        register_type = self.env['quality.point.test_type'].search([
            ('technical_name', '=', 'register_production'),
        ], limit=1)
        if not register_type:
            self.skipTest('Shop Floor is not installed')
        production = self._create_lot_matrix_production(planned_quantity=3)
        first, control = production.workorder_ids.sorted('sequence')
        point = self._create_visual_only_point('Native registration must not deadlock')
        point.write({'x_control_stage': 'in_process', 'test_type_id': register_type.id})
        registration = self._create_check_for_point(
            point, production_id=production.id, workorder_id=first.id,
        )
        self.assertFalse(registration.measurement_matrix_required)
        self.assertFalse(registration.sample_ids)
        self.assertFalse(registration.quality_quarantine_deferred)
        lot = self.env['stock.lot'].create({
            'name': 'NATIVE-REGISTER-NO-MATRIX', 'product_id': production.product_id.id,
            'company_id': production.company_id.id,
        })
        registration.write({'lot_id': lot.id, 'qty_done': 3})
        registration.action_next()
        self.assertEqual(registration.quality_state, 'pass')
        matrix_point = self._create_visual_only_point('Matrix after native registration')
        matrix_point.x_control_stage = 'in_process'
        check = self._create_check_for_point(
            matrix_point, production_id=production.id, workorder_id=control.id,
        )
        first.button_start(bypass=True)
        production.write({'qty_producing': 3, 'lot_producing_id': lot.id})
        self.assertEqual(len(check.get_measurement_matrix_data()['samples']), 3)
        self.assertEqual(production.qty_produced, 0)
        self.assertFalse((production.move_raw_ids | production.move_finished_ids).filtered(
            lambda move: move.state == 'done',
        ))

    def test_native_registration_is_not_a_required_matrix_verdict(self):
        production, check, _quarantine, _stock = self._create_quarantine_order()
        register_type = self.env['quality.point.test_type'].search([
            ('technical_name', '=', 'register_production'),
        ], limit=1)
        self.assertTrue(register_type)
        point = self._create_visual_only_point('Native registration is a fact, not a verdict')
        point.write({
            'x_control_stage': 'in_process', 'test_type_id': register_type.id,
            'company_id': production.company_id.id,
            'product_ids': [Command.set(production.product_id.ids)],
            'picking_type_ids': [Command.set(production.picking_type_id.ids)],
        })
        checks = production._quality_matrix_checks()
        self.assertIn(check.point_id, production._quality_required_points(checks))
        self.assertNotIn(point, production._quality_required_points(checks))

    def test_shop_floor_automatic_matrix_freezes_quantity_and_lot_scope(self):
        production = self._create_lot_matrix_production(planned_quantity=3)
        first, control = production.workorder_ids.sorted('sequence')
        point = self._create_visual_only_point('Immutable confirmed output scope')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(point, production_id=production.id, workorder_id=control.id)
        lot, other_lot = self.env['stock.lot'].create([
            {'name': name, 'product_id': production.product_id.id, 'company_id': production.company_id.id}
            for name in ['IMMUTABLE-FACT', 'OTHER-FACT']
        ])
        first.button_start(bypass=True)
        production.write({'qty_producing': 3, 'lot_producing_id': lot.id})
        production.set_qty_producing()
        before = check.get_measurement_matrix_data()['samples']
        check.update_measurement_visual_result(before[0]['id'], 'yes')
        with self.cr.savepoint(), self.assertRaises(UserError):
            production.qty_producing = 2
        with self.cr.savepoint(), self.assertRaises(UserError):
            production.lot_producing_id = other_lot
        production.set_qty_producing()
        self.assertEqual(production.qty_producing, 3)
        self.assertEqual(production.lot_producing_id, lot)
        self.assertEqual(check.sample_ids.ids, [sample['id'] for sample in before])
        self.assertEqual(check.sample_ids[0].visual_result, 'yes')
        self.assertFalse((production.move_raw_ids | production.move_finished_ids).filtered(
            lambda move: move.state == 'done',
        ))

    def test_shop_floor_operation_matrix_requires_explicit_full_fact_registration(self):
        production = self._create_lot_matrix_production(planned_quantity=3)
        first, control = production.workorder_ids.sorted('sequence')
        point = self._create_visual_only_point('Shop Floor direct operation matrix')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(point, production_id=production.id, workorder_id=control.id)
        lot = self.env['stock.lot'].create({
            'name': 'SHOP-FLOOR-DIRECT-FACT', 'product_id': production.product_id.id,
            'company_id': production.company_id.id,
        })
        first.button_start(bypass=True)
        production.write({'qty_producing': 3, 'lot_producing_id': lot.id})
        self.assertTrue(production.quality_shop_floor_registration_required)
        self.assertFalse(check.get_measurement_matrix_data()['samples'])
        production.set_qty_producing()
        self.assertFalse(production.quality_shop_floor_registration_required)
        self.assertEqual(len(check.get_measurement_matrix_data()['samples']), 3)
        self.assertEqual(check.automatic_sample_lot_id, lot)
        self.assertNotEqual(production.state, 'done')
        self.assertEqual(production.qty_produced, 0)
        self.assertFalse((production.move_raw_ids | production.move_finished_ids).filtered(lambda move: move.state == 'done'))

    def test_shop_floor_missing_batch_blocks_registration_without_posting(self):
        production = self._create_lot_matrix_production(planned_quantity=3)
        first, control = production.workorder_ids.sorted('sequence')
        point = self._create_visual_only_point('Missing mandatory batch')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(point, production_id=production.id, workorder_id=control.id)
        first.button_start(bypass=True)
        production.qty_producing = 3
        with self.cr.savepoint(), self.assertRaisesRegex(UserError, 'Вкажіть партію'):
            production.set_qty_producing()
        self.assertFalse(production.quality_registered_quantity)
        self.assertFalse(check.get_measurement_matrix_data()['samples'])
        self.assertFalse((production.move_raw_ids | production.move_finished_ids).filtered(lambda move: move.state == 'done'))

    def test_shop_floor_popup_reuses_existing_matrix_and_preserves_stock(self):
        from lxml import etree
        production = self._create_lot_matrix_production(planned_quantity=3)
        first, control = production.workorder_ids.sorted('sequence')
        point = self._create_visual_only_point('Popup keeps existing QC')
        point.x_control_stage = 'in_process'
        check = self._create_check_for_point(point, production_id=production.id, workorder_id=control.id)
        lot = self.env['stock.lot'].create({
            'name': 'SHOP-FLOOR-POPUP', 'product_id': production.product_id.id,
            'company_id': production.company_id.id,
        })
        first.button_start(bypass=True)
        production.write({'qty_producing': 2, 'lot_producing_id': lot.id})
        production.set_qty_producing()
        before = check.get_measurement_matrix_data()['samples']
        before_moves = (production.move_raw_ids | production.move_finished_ids).read(['state', 'quantity'])
        for _ in range(2):
            action = check.action_open_shop_floor_matrix()
            self.assertEqual(action['res_id'], check.id)
            self.assertEqual(action['target'], 'new')
            self.assertEqual(action['res_model'], 'quality.check')
            view = self.env.ref('quality_vataga.quality_check_shop_floor_matrix_form')
            self.assertEqual(action['views'], [(view.id, 'form')])
            arch = etree.fromstring(view.get_combined_arch())
            self.assertTrue(arch.xpath("//page[@name='quality_vataga_measurements'][@autofocus='autofocus']//field[@widget='quality_measurement_matrix']"))
            self.assertTrue(arch.xpath("//button[@name='action_scan_production_unit']"), 'Identity extension remains in the same form')
        self.assertEqual(check.get_measurement_matrix_data()['samples'], before)
        self.assertEqual(len(before), 2)
        self.assertEqual((production.move_raw_ids | production.move_finished_ids).read(['state', 'quantity']), before_moves)
        self.assertEqual(production.qty_produced, 0)
        self.assertNotEqual(production.state, 'done')

    def test_shop_floor_popup_rejects_nonproduction_check(self):
        point = self._create_visual_only_point('Not a production matrix')
        check = self._create_check_for_point(point)
        with self.assertRaises(UserError):
            check.action_open_shop_floor_matrix()

    def test_shop_floor_no_matrix_keeps_native_registration_and_production(self):
        production = self._create_lot_matrix_production(planned_quantity=1)
        lot = self.env['stock.lot'].create({
            'name': 'SHOP-FLOOR-NORMAL-MO', 'product_id': production.product_id.id,
            'company_id': production.company_id.id,
        })
        production.workorder_ids[:1].button_start(bypass=True)
        production.write({'qty_producing': 1, 'lot_producing_id': lot.id})
        self.assertFalse(production._quality_matrix_checks())
        self.assertFalse(production.quality_shop_floor_registration_required)
        production.set_qty_producing()
        self.assertFalse(production.quality_registered_quantity)
        self.assertFalse(production.quality_registered_lot_id)
        production.with_context(skip_backorder=True).button_mark_done()
        self.assertEqual(production.state, 'done')
        self.assertEqual(production.qty_produced, 1)

    def test_shop_floor_deferred_flag_invalidates_when_production_is_cancelled(self):
        production, check, _quarantine, _stock = self._create_quarantine_order()
        self.assertTrue(check.quality_quarantine_deferred)
        production.action_cancel()
        self.assertFalse(check.quality_quarantine_deferred)

    def test_combined_business_result_distinguishes_pending_partial_and_full(self):
        for good, text in ((5, 'усі вироби придатні'), (3, 'частковий брак'), (0, 'виявлено брак')):
            production, check, quarantine, stock = self._stage_c_order()
            self.assertEqual(production.quality_business_result, 'Очікує перевірку якості')
            self._stage_c_results(check, good)
            self.assertIn(text, production.quality_business_result)
            self.assertIn('Придатні: %s' % good, production.quality_business_distribution)
            self.assertEqual(check.quality_state, 'pass' if good == 5 else 'fail')

    def test_combined_scan_progress_survives_reopen_and_duplicate(self):
        production, check, _q, _s = self._unit_order(quantity=3)
        check.action_prepare_unit_labels()
        units = production.quality_unit_ids.sorted('suffix')
        wizard = self.env['quality.production.unit.scan'].create({'check_id': check.id, 'quick_pass': False})
        wizard._scan(units[0].code)
        wizard._scan(units[0].code)
        self.assertEqual((wizard.scanned_count, wizard.scan_total), (1, 3))
        reopened = self.env['quality.production.unit.scan'].create({'check_id': check.id, 'quick_pass': False})
        self.assertEqual(reopened.scanned_count, 1)
        for unit in units[1:]:
            reopened._scan(unit.code)
        self.assertIn('Усі вироби відскановано', reopened.scan_progress)
        self.assertEqual(reopened.action_finish_scanning()['type'], 'ir.actions.act_window_close')
        self.assertEqual(check.quality_state, 'none')
        self.assertFalse(check.sample_ids.filtered(lambda sample: sample.visual_result))

    def test_combined_profile_confirmation_uses_existing_assignment_audit(self):
        production, check, _q, _s = self._stage_c_order()
        self._stage_c_results(check, 3)
        alert = production.quality_production_case_ids
        coordinator = self._stage_c_user('profile-coordinator-%s' % production.id, ['quality.group_quality_manager', 'mrp.group_mrp_manager'])
        master = self._stage_c_user('profile-master-%s' % production.id, ['quality_vataga.group_quality_production_master'])
        executor = self._stage_c_user('profile-executor-%s' % production.id, ['quality_vataga.group_quality_production_executor', 'stock.group_stock_user'])
        centers = production.workorder_ids.workcenter_id
        self.assertEqual(len(centers), 1)
        centers.with_user(coordinator).write({'quality_profile_master_id': master.id, 'quality_profile_executor_id': executor.id})
        inspector = alert.user_id
        before = production._quality_linked_history_moves()
        alert.with_user(coordinator).action_apply_production_profile()
        self.assertEqual(alert.production_master_id, master)
        self.assertEqual(alert.production_executor_id, executor)
        self.assertEqual(alert.user_id, inspector)
        self.assertEqual(len(alert.production_decision_ids), 1)
        self.assertIn(centers.display_name, alert.production_decision_ids.reason)
        self.assertEqual(production._quality_linked_history_moves(), before)
        with self.cr.savepoint(), self.assertRaises(UserError):
            alert.with_user(coordinator).action_apply_production_profile()
        with self.cr.savepoint(), self.assertRaises(AccessError):
            alert.with_user(master).action_apply_production_profile()

    def test_combined_shared_inspection_center_never_selects_first_area(self):
        from ..models.production_case_ui import unique_production_center
        self.assertEqual(unique_production_center([(1, False, False), (9, True, False)]), 1)
        self.assertFalse(unique_production_center([(1, False, False), (2, False, False), (9, True, False)]))
        self.assertFalse(unique_production_center([(9, True, False)]))
        self.assertEqual(unique_production_center([(1, False, False), (2, False, True)]), 1)

    def test_combined_manual_change_requires_explicit_new_reason(self):
        _production, _check, _q, _s, alert, coordinator, master, executor = self._stage_c_ordinary()
        with self.cr.savepoint(), self.assertRaises(UserError):
            alert.with_user(coordinator).write({'production_executor_id': False})
        alert.with_user(coordinator).write({'production_executor_id': False, 'production_assignment_reason': 'Виконавець недоступний; потрібне нове призначення.'})
        self.assertEqual(len(alert.production_decision_ids.filtered(lambda event: event.event == 'assigned')), 2)
        self.assertFalse(alert.production_confirm_ready)
        self.assertIn('призначити', alert.production_next_action)
        self.assertEqual(alert.production_master_id, master)

    def test_combined_ordinary_next_actor_and_native_history_do_not_post(self):
        production, check, _q, _s, alert, _coordinator, master, executor = self._stage_c_ordinary()
        before = production._quality_linked_history_moves()
        self.assertTrue(alert.with_user(master).production_confirm_ready)
        alert.with_user(master).action_confirm_ordinary_production()
        self.assertIn(executor.display_name, alert.production_next_action)
        self.assertFalse(alert.with_user(master).production_case_can_execute)
        self.assertEqual(production._quality_linked_history_moves(), before)
        for _ in range(2):
            action = production.action_open_quality_stock_history()
            self.assertEqual(action['res_model'], 'stock.move.line')
            self.assertEqual(action['domain'][0][2], before.ids)
        self.assertFalse(alert.production_residual_operation_ids)
        self.assertEqual(check.quality_state, 'fail')

    def test_combined_escalation_reason_is_separate_and_frozen(self):
        _production, _check, _q, _s, alert, coordinator, master, _executor = self._stage_c_ordinary()
        ordinary_reason = alert.decision_reason
        category = self.env['approval.category'].create({'name': 'Combined explicit council', 'company_id': alert.company_id.id, 'approval_minimum': 1})
        alert.team_id.write({'quality_mrb_category_id': category.id})
        with self.cr.savepoint(), self.assertRaisesRegex(UserError, 'причину передачі'):
            alert.with_user(master).action_escalate_production_analysis()
        alert.with_user(master).write({'production_analysis_reason': 'Потрібне окреме дослідження конструкції.'})
        alert.with_user(master).action_escalate_production_analysis()
        self.assertEqual(alert.decision_reason, ordinary_reason)
        self.assertEqual(alert.production_decision_ids.filtered(lambda event: event.event == 'escalated').reason, 'Потрібне окреме дослідження конструкції.')
        with self.cr.savepoint(), self.assertRaises(UserError):
            alert.with_user(coordinator).write({'production_analysis_reason': 'Змінена історія'})
