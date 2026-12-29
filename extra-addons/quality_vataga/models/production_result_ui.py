"""Read-only business result and native Stock navigation, without new postings."""
from collections import defaultdict

from odoo import _, api, fields, models


class ProductionResultPresentation(models.Model):
    _inherit = 'mrp.production'

    quality_business_result = fields.Char(string='Результат контролю якості', compute='_compute_quality_business_result', compute_sudo=True)
    quality_business_distribution = fields.Char(string='Кількісний результат контролю', compute='_compute_quality_business_result', compute_sudo=True)

    @api.depends('quality_quarantine_check_ids.quality_state', 'quality_quarantine_check_ids.sample_ids.sample_result',
                 'quality_quarantine_check_ids.sample_ids.unit_id', 'quality_quarantine_check_ids.sample_ids.is_complete',
                 'quality_quarantine_check_ids.x_control_stage',
                 'quality_quarantine_check_ids.measurement_matrix_required',
                 'quality_quarantine_check_ids.can_pass_measurement_check',
                 'quality_quarantine_check_ids.quality_recheck_of_id',
                 'quality_quarantine_check_ids.lot_id', 'quality_quarantine_check_ids.point_id',
                 'quality_quarantine_check_ids.workorder_id', 'quality_quarantine_check_ids.automatic_sample_count',
                 'quality_quarantine_check_ids.automatic_sample_lot_id', 'picking_type_id.quality_quarantine_location_id',
                 'quality_disposition_ids', 'state', 'quality_registered_quantity', 'quality_registered_lot_id')
    def _compute_quality_business_result(self):
        for production in self:
            production.quality_business_result = False
            production.quality_business_distribution = False
            blocked_final = production._quality_blocking_final_checks()
            if blocked_final:
                production.quality_business_result = (
                    _('Випуск заблоковано — фінальний контроль не пройдено')
                    if 'fail' in blocked_final.mapped('quality_state')
                    else _('Очікує завершення фінального контролю')
                )
                continue
            checks = production._quality_matrix_checks()
            points = production._quality_required_points(checks)
            if not points or not production.picking_type_id.quality_quarantine_location_id:
                if not points and not checks and production.quality_quarantine_check_ids.filtered(
                    lambda check: check.x_control_stage == 'final' and check.measurement_matrix_required
                ):
                    production.quality_business_result = _('Фінальний контроль пройдено')
                continue
            effective = production._quality_effective_checks(checks)
            pending = (_('Очікує перевірку якості'))
            production.quality_business_result = pending
            if (not effective or effective.point_id != points or any(check.quality_state == 'none'
                    or not check.sample_ids or not check.equipment_selection_complete
                    or check.automatic_sample_count != len(check.sample_ids)
                    or any(not sample.is_complete for sample in check.sample_ids) for check in effective)):
                continue
            # Native disposition is already the validated per-piece intersection
            # across mandatory points. Never sum FAIL counts across different QCP.
            disposition = production.quality_disposition_ids
            good = bad = None
            if len(disposition) == 1:
                good, bad = disposition.good_qty, disposition.bad_qty
            else:
                coverage, failed = defaultdict(set), set()
                anonymous_checks = effective.filtered(lambda check: any(not sample.unit_id for sample in check.sample_ids))
                ambiguous = any(len(anonymous_checks.filtered(lambda other:
                    (other.automatic_sample_lot_id or other.lot_id) == (check.automatic_sample_lot_id or check.lot_id))) > 1
                    for check in anonymous_checks)
                if ambiguous and any(check.quality_state == 'fail' for check in effective):
                    production.quality_business_result = _('Контроль завершено — виявлено брак')
                    production.quality_business_distribution = _('Кількісний розподіл визначається за підтвердженим розподілом ВТК. Зразки різних перевірок без індивідуальних ID не ототожнюються.')
                    continue
                for check in effective:
                    lot = check.automatic_sample_lot_id or check.lot_id
                    for sample in check.sample_ids:
                        # For anonymous multi-point PASS this only counts the
                        # confirmed batch once. FAIL intersections are never
                        # guessed from matching row numbers of unrelated checks.
                        key = ('unit', sample.unit_id.id) if sample.unit_id else ('sample', lot.id, sample.sample_number)
                        coverage[key].add(check.point_id.id)
                        if sample.sample_result == 'fail':
                            failed.add(key)
                if coverage and all(seen == set(points.ids) for seen in coverage.values()):
                    good, bad = len(coverage) - len(failed), len(failed)
            if good is None or bad is None or good + bad <= 0:
                continue
            production.quality_business_distribution = _('Придатні: %(good)g; брак: %(bad)g; перевірено: %(total)g.', good=good, bad=bad, total=good + bad)
            production.quality_business_result = (_('Контроль завершено — усі вироби придатні') if not bad else
                _('Контроль завершено — частковий брак') if good else _('Контроль завершено — виявлено брак'))

    def _quality_linked_history_moves(self):
        self.ensure_one()
        production = self.sudo()
        moves = production.move_raw_ids | production.move_finished_ids
        moves |= production.move_finished_ids.quality_release_move_ids
        moves |= production.quality_disposition_ids.source_move_ids | production.quality_disposition_ids.release_move_ids
        cases = production.quality_all_production_case_ids
        moves |= cases.quality_native_scrap_ids.move_ids
        moves |= cases.production_residual_operation_ids.scrap_id.move_ids | cases.production_residual_operation_ids.release_move_id
        repairs = cases.production_c_repair_ids
        moves |= repairs.move_ids | repairs.move_id
        unbuilds = cases.quality_unbuild_ids
        moves |= unbuilds.consume_line_ids | unbuilds.produce_line_ids
        moves |= unbuilds.quality_sort_picking_id.move_ids | unbuilds.quality_component_scrap_ids.move_ids
        moves |= self.env['stock.scrap'].sudo().search([
            ('quality_replacement_source_id', 'in', repairs.move_ids.move_line_ids.ids),
            ('company_id', '=', production.company_id.id)]).move_ids
        moves |= production._quality_scope_units().movement_line_ids.move_id
        # Explicit receipt -> quality-release and native returns, not a broad
        # product/lot search that would mix other productions or companies.
        moves |= moves.quality_release_move_ids | moves.returned_move_ids
        return moves.filtered(lambda move: move.company_id == production.company_id)

    def action_open_quality_stock_history(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        moves = self._quality_linked_history_moves()
        # Metadata aggregation does not grant access: standard Stock ACL/rules
        # are evaluated in the requesting user's environment by the native view.
        return {'type': 'ir.actions.act_window', 'name': _('Повна історія переміщень виробництва'),
                'res_model': 'stock.move.line', 'view_mode': 'tree,form',
                'domain': [('move_id', 'in', moves.ids), ('company_id', '=', self.company_id.id)],
                'context': dict(self.env.context, create=False)}
