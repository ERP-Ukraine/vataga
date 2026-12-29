"""Unanimous C deviation: native Stock, original FAIL, exact proven identities."""
from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError

from .production_residual_stock import case_context
from .production_unit_stock import unit_allocation_context


TOKEN = object()
KEY = 'quality_vataga_c_deviation'


class DeviationDecision(models.Model):
    _inherit = 'quality.production.case.decision'

    decision_type = fields.Selection(selection_add=[('accept_as_is', 'Прийнято з відхиленням')],
                                    ondelete={'accept_as_is': 'set null'})


class DeviationCase(models.Model):
    _inherit = 'quality.alert'

    production_case_status = fields.Selection(selection_add=[('deviation', 'Прийнято з відхиленням')])

    def _c_deviation_scope(self):
        self.ensure_one()
        case = self.sudo()
        scopes = case._production_residual_scope(lock=True)
        ids = [uid for row in scopes for uid in row.get('held_unit_ids', [])]
        if (not ids or len(ids) != len(set(ids)) or len(ids) != sum(row['quantity'] for row in scopes)
                or any(not row.get('unit_stock_proven') for row in scopes)):
            raise UserError(_('Потрібні точні доведені фізичні ID всього залишку карантину C.'))
        warehouse = case.production_case_mo_id.picking_type_id.warehouse_id
        destination = warehouse.lot_stock_id
        if (warehouse.code != 'CAB' or not warehouse.int_type_id or not destination.active
                or destination.usage != 'internal' or destination.quality_quarantine
                or destination.company_id != case.company_id or destination.warehouse_id != warehouse):
            raise UserError(_('Потрібні штатний внутрішній тип і придатні запаси на складі CAB цієї компанії.'))
        return scopes

    def _prepare_board_quarantine_approval(self):
        if not self.production_case_mo_id or self.decision_type != 'accept_as_is':
            return super()._prepare_board_quarantine_approval()
        if not (self.decision_reason or '').strip():
            raise UserError(_('Вкажіть причину прийняття з відхиленням.'))
        return {'production_residual_approval': self._c_deviation_scope()}

    def _execute_production_residual(self):
        if self.decision_type != 'accept_as_is':
            return super()._execute_production_residual()
        self._authority_actor('board')
        case = self.sudo()
        decision, request = case.production_current_decision_id, case.quality_mrb_request_id
        if (case.production_route != 'board' or not self.env.user.has_group('stock.group_stock_user')
                or not decision or decision.route != 'board' or decision.event != 'confirmed'
                or decision.decision_type != 'accept_as_is' or decision.executor_id != self.env.user
                or not case.is_approved or case.approved_by_id != self.env.user or not request):
            raise AccessError(_('Відхилення виконує призначений учасник техради з правами складу після колективного погодження.'))
        request._quality_mrb_require_consensus()
        scopes = self._c_deviation_scope()
        if scopes != decision.scope or scopes != case.production_residual_approval:
            raise UserError(_('Фізичний залишок не відповідає погодженій версії відхилення.'))
        # Native document defaults must not be injectable by the RPC caller.
        clean = self.with_context(case_context(self.env))
        context = unit_allocation_context(clean.env, quarantine=True)
        context[KEY] = TOKEN
        piece = self.env.ref('uom.product_uom_unit')
        warehouse = case.production_case_mo_id.picking_type_id.warehouse_id
        with self.env.cr.savepoint():
            picking = self.env['stock.picking'].with_context(context).create({
                'picking_type_id': warehouse.int_type_id.id, 'company_id': case.company_id.id,
                'location_id': self.env['stock.move.line'].browse(scopes[0]['id']).location_dest_id.id,
                'location_dest_id': warehouse.lot_stock_id.id, 'origin': case.display_name})
            for scope in scopes:
                source = self.env['stock.move.line'].browse(scope['id'])
                move = self.env['stock.move'].with_context(context).create({
                    'name': _('Прийнято з відхиленням: %s', case.display_name), 'origin': case.display_name,
                    'company_id': case.company_id.id, 'product_id': source.product_id.id,
                    'product_uom': piece.id, 'product_uom_qty': scope['quantity'],
                    'picking_id': picking.id, 'picking_type_id': warehouse.int_type_id.id,
                    'location_id': source.location_dest_id.id, 'location_dest_id': warehouse.lot_stock_id.id,
                    'quality_board_accepted': True})
                operation = self.env['quality.production.residual.operation'].sudo().with_context(context).create({
                    'alert_id': case.id, 'disposition_id': decision.disposition_id.id,
                    'source_line_id': source.id, 'quantity': scope['quantity'], 'release_move_id': move.id,
                    'executed_by_id': self.env.uid, 'executed_at': fields.Datetime.now(), 'snapshot': scope})
                move._action_confirm(merge=False)
                move.move_line_ids.unlink()
                move.write({'move_line_ids': [Command.create({
                    'picking_id': picking.id, 'product_id': source.product_id.id, 'product_uom_id': piece.id,
                    'location_id': source.location_dest_id.id, 'location_dest_id': warehouse.lot_stock_id.id,
                    'lot_id': source.lot_id.id, 'quantity': 1, 'picked': True,
                    'quality_unit_ids': [Command.set([uid])]}) for uid in scope['held_unit_ids']], 'picked': True})
                if operation.decision_id != decision:
                    raise UserError(_('Аудит відхилення не відповідає поточному рішенню.'))
            picking.with_context(cancel_backorder=True)._action_done()
            if (picking.state != 'done' or len(picking.move_line_ids) != sum(row['quantity'] for row in scopes)
                    or set(picking.move_line_ids.quality_unit_ids.ids) != {uid for row in scopes for uid in row['held_unit_ids']}):
                raise UserError(_('Немає точного складського доказу прийняття погоджених ID.'))
            case._record_board_quarantine_execution({'board_transfer_id': picking.id})
            self._authority_note(_('Прийнято з відхиленням %(qty)s шт. за колективним MRB %(request)s. Первинний QC FAIL та фізичні ID збережено.',
                                   qty=sum(row['quantity'] for row in scopes), request=request.display_name))
        return True

    @api.depends('production_residual_operation_ids.release_move_id.state')
    def _compute_case_status(self):
        super()._compute_case_status()
        for case in self.filtered(lambda row: row.production_residual_operation_ids.release_move_id):
            case.production_case_status = 'deviation'
            case.production_case_reason = _('Прийнято з відхиленням за колективним MRB. Первинний результат QC не змінено.')


class DeviationUnit(models.Model):
    _inherit = 'quality.production.unit'

    def _check_stock_selection(self, move, line=False):
        if self.env.context.get(KEY) is not TOKEN:
            return super()._check_stock_selection(move, line)
        self.ensure_one()
        operation = self.env['quality.production.residual.operation'].sudo().search([('release_move_id', '=', move.id)])
        source = self.sudo()._current_stock_line()
        case = operation.alert_id
        if (len(operation) != 1 or not source or source != operation.source_line_id
                or self.state != 'active' or self.id not in operation.snapshot.get('held_unit_ids', [])
                or case.production_current_decision_id != operation.decision_id or not case.is_approved
                or operation.decision_id.decision_type != 'accept_as_is' or case.production_route != 'board'
                or not move.quality_board_accepted or move.product_id != self.product_id
                or move.company_id != self.company_id or move.location_id != source.location_dest_id
                or move.location_dest_id != case.production_case_mo_id.picking_type_id.warehouse_id.lot_stock_id
                or (line and (line.lot_id != self.lot_id or line.product_id != self.product_id
                    or line.company_id != self.company_id or line.location_id != move.location_id
                    or line.location_dest_id != move.location_dest_id or line.owner_id or line.package_id
                    or line.result_package_id))):
            raise UserError(_('Фізичний ID не відповідає доведеному прийняттю з відхиленням C.'))
        return source
