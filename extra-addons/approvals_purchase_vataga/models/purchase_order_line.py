from odoo import api, fields, models, _
from odoo.exceptions import AccessError

from ..internal import INTERNAL, PO_APPROVAL
from ..rfq_scope import current_scope


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    vataga_origin_approval_line_ids = fields.Many2many(
        'approval.product.line', 'vataga_pol_approval_line_rel', 'purchase_line_id', 'approval_line_id',
        readonly=True, copy=False, exportable=False, groups='purchase.group_purchase_user')

    def copy_data(self, default=None):
        values = super().copy_data(default)
        if self.env.context.get('_vataga_po_approval') is PO_APPROVAL:
            sources = self.env['approval.product.line'].with_context(vataga_purchase_registry=False)
            matches = sources._vataga_purchase_matches_sql()
            origins = {line.id: set() for line in self}
            if matches is not None and self:
                from odoo.tools import SQL
                self.env.cr.execute(SQL('SELECT id, purchase_line_id FROM (%s) evidence '
                                        'WHERE purchase_line_id IN %s', matches, tuple(self.ids)))
                for source_id, purchase_line_id in self.env.cr.fetchall():
                    origins[purchase_line_id].add(source_id)
            for line, vals in zip(self, values):
                vals['vataga_origin_approval_line_ids'] = [fields.Command.set(sorted(origins[line.id]))]
        return values

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_vataga_po_approval') is not PO_APPROVAL and (
                any('vataga_origin_approval_line_ids' in vals for vals in vals_list)
                or 'default_vataga_origin_approval_line_ids' in self.env.context):
            raise AccessError(_('Походження закупочної позиції встановлює лише сервер.'))
        if current_scope(self.env.cr) is None:
            return super().create(vals_list)
        # Fail closed if an extension bypasses native PO searches via browse.
        order_ids = [vals.get('order_id') or self.env.context.get('default_order_id')
                     for vals in vals_list]
        self.env['purchase.order'].browse([oid for oid in order_ids if oid])._vataga_assert_new_order_scope()
        lines = super().create(vals_list)
        lines.order_id._vataga_assert_new_order_scope()
        return lines

    def write(self, vals):
        if 'vataga_origin_approval_line_ids' in vals:
            raise AccessError(_('Походження закупочної позиції змінювати заборонено.'))
        if current_scope(self.env.cr) is None:
            return super().write(vals)
        self.order_id._vataga_assert_new_order_scope()
        if vals.get('order_id'):
            self.env['purchase.order'].browse(vals['order_id'])._vataga_assert_new_order_scope()
        result = super().write(vals)
        self.order_id._vataga_assert_new_order_scope()
        return result

    def unlink(self):
        if current_scope(self.env.cr) is not None:
            self.order_id._vataga_assert_new_order_scope()
        self.check_access_rights('unlink')
        self.check_access_rule('unlink')
        # Limited elevation for a denial/audit invariant only. This neither
        # exposes a request nor approves it. Legacy links must leave a durable
        # tombstone BEFORE their FK is cleared by deletion of a draft RFQ.
        lines = self.env['approval.product.line'].sudo().search([
            ('purchase_order_line_id', 'in', self.ids),
            ('approval_request_id.approval_type', '=', 'purchase'),
        ])
        requests = lines.approval_request_id
        if requests:
            requests._vataga_lock()
            requests.filtered(lambda r: not r.vataga_rfq_created).with_context(
                _vataga_internal=INTERNAL).write({'vataga_rfq_created': True})
        return super().unlink()
