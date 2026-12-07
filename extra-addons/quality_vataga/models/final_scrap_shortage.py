"""Final quality scrap -> native forecast and one buyer activity, never procurement.

The JSON is an event receipt, not a quantity ledger. Stock, purchase pipeline
and Buy/Make rules remain owned by Odoo. No historical scrap is backfilled.
"""
import logging

from markupsafe import Markup
from psycopg2 import OperationalError

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.float_utils import float_is_zero
from odoo.tools.misc import formatLang

from .incoming_hold import incoming_context
from .production_disassembly_stock import disassembly_context
from .production_case_repair import repair_context

_TOKEN = object()
_KEY = 'quality_vataga_shortage_receipt'
_logger = logging.getLogger(__name__)


def _audit_context(env):
    # Existing guards allow only their own server capabilities. This private
    # path writes the E receipt alone, never stock fields or business decisions.
    return {**incoming_context(env), **disassembly_context(env), **repair_context(env), _KEY: _TOKEN}


class FinalScrapShortage(models.Model):
    _inherit = 'stock.scrap'

    quality_shortage_evidence = fields.Json(string='Розрахунок дефіциту', readonly=True, copy=False)
    quality_shortage_summary = fields.Text(string='Дефіцит і поповнення', compute='_compute_quality_shortage_summary')
    quality_shortage_retry = fields.Boolean(compute='_compute_quality_shortage_summary')

    @api.depends('quality_shortage_evidence', 'state')
    def _compute_quality_shortage_summary(self):
        labels = {'covered': _('Непокритого дефіциту немає.'),
                  'notified': _('Відповідальному закупівельнику призначено дію.'),
                  'configuration': _('Налаштуйте відповідального за товар: активний користувач із правами закупівель та доступом до компанії.'),
                  'notification_error': _('Списання виконано. Не вдалося перевірити дефіцит або повідомити закупівельника; повторіть перевірку без повторного списання.'),
                  'consignment': _('Власність постачальника: поповнення власних запасів не ініціюється.')}
        for scrap in self:
            data = scrap.quality_shortage_evidence or {}
            scrap.quality_shortage_retry = data.get('status') in ('configuration', 'notification_error')
            scrap.quality_shortage_summary = (labels.get(data.get('status'), '') +
                (_('\nНепокритий дефіцит: %(shortage)s %(uom)s\nПрогноз: %(forecast)s; закупівлі в роботі: %(pipeline)s.',
                   shortage=formatLang(self.env, data.get('shortage', 0), dp='Product Unit of Measure'),
                   uom=scrap.product_id.uom_id.name,
                   forecast=formatLang(self.env, data.get('forecast', 0), dp='Product Unit of Measure'),
                   pipeline=formatLang(self.env, data.get('pipeline', 0), dp='Product Unit of Measure')) if 'forecast' in data else ''))

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(['quality_shortage_evidence']).get('quality_shortage_evidence')
        if any(vals.get('quality_shortage_evidence', default) for vals in vals_list):
            raise AccessError(_('Розрахунок дефіциту створюється лише після фактичного списання.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'quality_shortage_evidence' in vals and (
                set(vals) != {'quality_shortage_evidence'} or self.env.context.get(_KEY) is not _TOKEN):
            raise AccessError(_('Історію розрахунку дефіциту не можна підмінити.'))
        return super().write(vals)

    def _quality_shortage_source(self):
        self.ensure_one()
        scrap = self.sudo()
        alert = scrap.quality_production_case_id or scrap.quality_d_unbuild_id.quality_alert_id
        if not alert and scrap.quality_replacement_source_id:
            alert = scrap.quality_replacement_source_id.move_id.repair_id.quality_c_alert_id
        hold = scrap.quality_incoming_disposition_id.hold_id
        alert = alert or hold.component_alert_id or hold.alert_ids[:1]
        warehouse = (alert.production_case_mo_id.picking_type_id.warehouse_id
                     if alert.production_case_mo_id else hold.destination_id.warehouse_id)
        if not warehouse or warehouse.code != 'CAB' or warehouse.company_id != scrap.company_id:
            return False
        if not (alert or hold):
            return False
        return warehouse, alert, hold

    def do_scrap(self):
        new = self.filtered(lambda row: row.state != 'done')
        result = super().do_scrap()
        for scrap in new.filtered(lambda row: row.state == 'done').sorted('id'):
            scrap._quality_try_notify_shortage()
        return result

    def action_quality_shortage_retry(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Потрібні права працівника складу.'))
        if self.state != 'done' or not self.quality_shortage_retry:
            raise UserError(_('Повторна перевірка доступна лише для проведеного списання з невдалим повідомленням або неналаштованим відповідальним.'))
        self._quality_try_notify_shortage()
        return True

    def _quality_try_notify_shortage(self):
        self.ensure_one()
        # Flush the valid stock operation outside the notification savepoint:
        # stock errors must still abort. A failed activity must not undo Stock.
        self.env.flush_all()
        try:
            with self.env.cr.savepoint():
                self._quality_notify_shortage()
        except OperationalError:
            # Serialization/deadlock/connection failures belong to Odoo's
            # transaction retry, not to a successful notification receipt.
            raise
        except Exception:
            _logger.exception('Quality shortage notification failed for scrap %s', self.id)
            self.with_context(_audit_context(self.env)).write({'quality_shortage_evidence': {
                'status': 'notification_error', 'scrap_id': self.id,
                'checked_at': fields.Datetime.to_string(fields.Datetime.now()),
            }})

    def _quality_notify_shortage(self):
        self.ensure_one()
        source = self._quality_shortage_source()
        if self.state != 'done' or not source:
            return
        warehouse, alert, hold = source
        # A real write serializes receipts AND different scraps of this product.
        # Under repeatable-read Odoo retries a stale competing transaction.
        product = self.product_id.sudo().with_context({}, allowed_company_ids=[self.company_id.id]).with_company(self.company_id)
        product.write({'write_date': fields.Datetime.now()})
        product.flush_recordset(['write_date'])
        self.invalidate_recordset(['quality_shortage_evidence'])
        previous = self.quality_shortage_evidence or {}
        if previous and previous.get('status') not in ('configuration', 'notification_error'):
            return
        eligible = self.env['stock.location'].sudo().search([
            ('id', 'child_of', warehouse.view_location_id.id), ('usage', '=', 'internal'),
            ('scrap_location', '=', False), ('quality_quarantine', '=', False),
            ('company_id', 'in', [False, self.company_id.id])])
        # Native warehouse forecast includes confirmed supply (also receipts
        # pending inspection). Exclude existing quarantined stock from supply;
        # never subtract reservations a second time or add scrap_qty as demand.
        native = product.with_context(warehouse=warehouse.id, owner_id=False)
        available = product.with_context(location=eligible.ids, strict=True, owner_id=False).qty_available if eligible else 0
        forecast = native.virtual_available - native.qty_available + available
        pipeline = product._get_quantity_in_progress(warehouse_ids=warehouse.ids)[1].get((product.id, warehouse.id), 0)
        shortage = max(0, -forecast - pipeline)
        if float_is_zero(shortage, precision_rounding=product.uom_id.rounding):
            shortage = 0
        try:
            rules = product._get_rules_from_location(warehouse.lot_stock_id)
            routes = sorted(set(rules.mapped('action')) & {'buy', 'manufacture'})
        except UserError:
            # Invalid replenishment rules must not undo an authorized scrap.
            # The activity explicitly asks the buyer to verify the native route.
            routes = []
        data = {'warehouse_id': warehouse.id, 'company_id': self.company_id.id,
                'product_id': product.id, 'scrap_id': self.id, 'scrapped': self.product_uom_id._compute_quantity(self.scrap_qty, product.uom_id),
                'available': available, 'reserved': native.qty_available - native.free_qty,
                'incoming': native.incoming_qty, 'outgoing': native.outgoing_qty,
                'forecast': forecast, 'pipeline': pipeline, 'shortage': shortage, 'routes': routes,
                'checked_at': fields.Datetime.to_string(fields.Datetime.now()),
                'mo_id': alert.production_case_mo_id.id if alert else False, 'alert_id': alert.id,
                'status': 'covered'}
        if self.owner_id:
            data['status'] = 'consignment'
        elif shortage:
            buyer = product.responsible_id
            purchase = self.env.ref('purchase.group_purchase_user', raise_if_not_found=False)
            if (not buyer.active or buyer.share or self.company_id not in buyer.company_ids
                    or not purchase or purchase not in buyer.groups_id):
                data['status'] = 'configuration'
            else:
                self._quality_upsert_shortage_activity(data, buyer, warehouse)
        self.with_context(_audit_context(self.env)).write({'quality_shortage_evidence': data})

    def _quality_upsert_shortage_activity(self, data, buyer, warehouse):
        self.ensure_one()
        previous = self.sudo().search([('company_id', '=', self.company_id.id),
            ('product_id', '=', self.product_id.id), ('quality_shortage_evidence', '!=', False)], order='id')
        previous = previous.filtered(lambda row: (row.quality_shortage_evidence or {}).get('warehouse_id') == warehouse.id)
        todo = self.env.ref('mail.mail_activity_data_todo')
        Activity = self.env['mail.activity'].sudo()
        activities = Activity.browse([row.quality_shortage_evidence.get('activity_id') for row in previous
                                     if row.quality_shortage_evidence.get('activity_id')]).exists().filtered(
            lambda item: item.res_model == 'product.product' and item.res_id == self.product_id.id
            and item.activity_type_id == todo)
        activity = activities[:1]
        ids = set(activity.ids and [row.id for row in previous
            if row.quality_shortage_evidence.get('activity_id') == activity.id] or []) | {self.id}
        scraps = self.sudo().browse(sorted(ids))
        lines = []
        for scrap in scraps:
            source = scrap._quality_shortage_source()
            alert = source[1] if source else self.env['quality.alert']
            lines.append(Markup('<li><a href="/web#model=stock.scrap&amp;id=%s&amp;view_type=form">%s</a>: %s %s; %s; %s</li>') % (
                scrap.id, scrap.display_name, scrap.scrap_qty, scrap.product_uom_id.name,
                alert.production_case_mo_id.display_name or scrap.origin or '',
                Markup('<a href="/web#model=quality.alert&amp;id=%s&amp;view_type=form">%s</a>') % (alert.id, alert.display_name) if alert else ''))
        route = _('Закупівля') if 'buy' in data['routes'] else (_('Виробництво') if 'manufacture' in data['routes'] else _('Перевірити штатний маршрут поповнення'))
        note = Markup('<p>%s: %s. %s: %s %s. %s. %s</p><ul>%s</ul>') % (
            self.product_id.display_name, warehouse.name, _('Непокритий дефіцит'), data['shortage'], self.product_id.uom_id.name,
            route, _('Перевірте стандартний прогноз і наявні закупівлі; автоматичного замовлення немає.'), Markup('').join(lines))
        values = {'user_id': buyer.id, 'summary': _('Непокритий дефіцит після списання ВТК: %s', warehouse.code), 'note': note,
                  'date_deadline': fields.Date.context_today(self)}
        if activity:
            activity.write(values)
        else:
            activity = Activity.create(dict(values, res_model_id=self.env['ir.model']._get_id('product.product'),
                res_id=self.product_id.id, activity_type_id=todo.id))
        data.update(status='notified', buyer_id=buyer.id, activity_id=activity.id)
