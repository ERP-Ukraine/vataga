"""Editable metadata does not change the approved procurement terms."""
from markupsafe import Markup

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from ..policy import line_errors


class ApprovalProductLine(models.Model):
    _inherit = 'approval.product.line'

    vataga_comment = fields.Text(string='Коментар')
    vataga_selected_supplier_id = fields.Many2one(
        'res.partner', string='Обраний постачальник', readonly=True, copy=False, check_company=True)
    vataga_supplier_id = fields.Many2one(
        'res.partner', string='Постачальник', compute='_compute_vataga_supplier',
        inverse='_inverse_vataga_supplier', compute_sudo=False, copy=False,
        domain="[('active', '=', True), '|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        context={'res_partner_search_mode': 'supplier'},
        help='Очищення ручного вибору повертає стандартну пропозицію Odoo. Ціни беруться з наявних умов постачальника.')
    vataga_can_comment = fields.Boolean(compute='_compute_vataga_metadata_access', compute_sudo=False)
    vataga_can_choose_supplier = fields.Boolean(compute='_compute_vataga_metadata_access', compute_sudo=False)
    vataga_rfq_issue = fields.Char(string='Причина блокування', compute='_compute_vataga_rfq_issue', compute_sudo=False)

    def write(self, vals):
        if ('vataga_comment' in vals and set(vals) - {'vataga_comment', 'vataga_supplier_id'}
                and all(line.approval_request_id._vataga_is_purchase() for line in self)):
            # Draft forms/imports can save a comment alongside ordinary terms.
            # The original guards still decide whether those terms are editable.
            with self.env.cr.savepoint():
                result = super().write({key: value for key, value in vals.items() if key != 'vataga_comment'})
                self.write({'vataga_comment': vals['vataga_comment']})
                return result
        return super().write(vals)

    def _vataga_metadata_access(self, supplier=False):
        self.ensure_one()
        request = self.approval_request_id
        if not request or request.approval_type != 'purchase':
            return False
        request._vataga_check_access()
        if not self.check_access_rights('write', raise_exception=False):
            return False
        if self.company_id and self.company_id not in self.env.companies:
            return False
        if supplier:
            return (self.env.user.has_group('purchase.group_purchase_user')
                    and request.request_status == 'approved'
                    and not request._vataga_has_purchase_history())
        return (request.request_owner_id == self.env.user
                or self.env.user.has_group('approvals.group_approval_manager')
                or self.env.user.has_group('purchase.group_purchase_manager'))

    @api.depends('approval_request_id.request_owner_id', 'approval_request_id.request_status',
                 'approval_request_id.approval_type',
                 'approval_request_id.vataga_rfq_created', 'approval_request_id.vataga_origin_purchase_order_ids',
                 'approval_request_id.product_line_ids.purchase_order_line_id', 'company_id')
    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_vataga_metadata_access(self):
        for line in self:
            try:
                line.vataga_can_comment = line._vataga_metadata_access()
                line.vataga_can_choose_supplier = line._vataga_metadata_access(supplier=True)
            except AccessError:
                line.vataga_can_comment = line.vataga_can_choose_supplier = False

    @api.depends('product_id', 'product_uom_id', 'quantity', 'vataga_selected_supplier_id',
                 'purchase_order_line_id', 'purchase_order_line_id.order_id.partner_id',
                 'approval_request_id.approval_type', 'approval_request_id.request_status',
                 'approval_request_id.vataga_rfq_created')
    @api.depends_context('uid', 'company', 'allowed_company_ids', 'tz')
    def _compute_vataga_supplier(self):
        purchases = self.filtered(lambda line: line.approval_request_id.approval_type == 'purchase')
        for line in self - purchases:
            line.vataga_supplier_id = False
        if not purchases:
            return
        orders = self.env['purchase.order']
        purchase_lines = self.env['purchase.order.line']
        actual_partners = {}
        if (orders.check_access_rights('read', raise_exception=False)
                and purchase_lines.check_access_rights('read', raise_exception=False)):
            visible_orders = orders.search([('order_line', 'in', purchases.purchase_order_line_id.ids),
                                            ('company_id', 'in', self.env.companies.ids)])
            visible_lines = purchase_lines.search([
                ('id', 'in', purchases.purchase_order_line_id.ids), ('order_id', 'in', visible_orders.ids)])
            actual_partners = {line.id: line.order_id.partner_id for line in visible_lines}
        history = {}
        for request in purchases.approval_request_id:
            history[request.id] = request._vataga_has_purchase_history() if isinstance(request.id, int) else False
        for line in purchases:
            partner = line.vataga_selected_supplier_id
            if not partner and history.get(line.approval_request_id.id):
                partner = actual_partners.get(line.purchase_order_line_id.id, self.env['res.partner'])
            elif not partner and line.approval_request_id.request_status == 'approved':
                try:
                    partner = line._vataga_seller().partner_id
                except (AccessError, UserError):
                    partner = self.env['res.partner']
            line.vataga_supplier_id = partner

    def _inverse_vataga_supplier(self):
        # The public write route above resolves the input to the private
        # stored choice after checks. No generic inverse grants write access.
        raise AccessError(_('Зміну постачальника має перевірити серверна операція позиції.'))

    def _vataga_write_line_metadata(self, vals):
        self.check_access_rights('write')
        self.check_access_rights('read')
        self.check_access_rule('read')
        requests = self.approval_request_id
        requests._vataga_lock()
        for line in self:
            if 'vataga_comment' in vals and not line._vataga_metadata_access():
                raise AccessError(_('Недостатньо прав для зміни коментаря позиції.'))
            if 'vataga_supplier_id' in vals:
                if not line._vataga_metadata_access(supplier=True):
                    raise AccessError(_('Постачальника може змінити закупщик затвердженої заявки до створення ЗНКП.'))
                if vals['vataga_supplier_id']:
                    partner = self.env['res.partner'].search([
                        ('id', '=', vals['vataga_supplier_id']), ('active', '=', True),
                        ('company_id', 'in', [False, line.approval_request_id.company_id.id])], limit=1)
                    if not partner:
                        raise ValidationError(_('Виберіть доступного існуючого постачальника компанії заявки.'))
        old_comments = {line.id: line.vataga_comment for line in self}
        # Do not give the elevated inverse an unrestricted public write path.
        native = dict(vals)
        if 'vataga_supplier_id' in native:
            native['vataga_selected_supplier_id'] = native.pop('vataga_supplier_id')
        with self.env.cr.savepoint():
            result = self._vataga_native_write_line_metadata(native)
            self.invalidate_recordset(list(native) + ['vataga_supplier_id', 'vataga_rfq_issue'])
            for line in self:
                if 'vataga_comment' in vals and (old_comments[line.id] or '') != (line.vataga_comment or ''):
                    line._vataga_log_comment(old_comments[line.id], line.vataga_comment)
            return result

    def _vataga_log_comment(self, old, new):
        self.ensure_one()
        # Chatter's normal author/date fields are the audit identity/time.
        # Only this escaped note may use elevated posting on a read-only parent.
        body = Markup('<p>%s</p><p>%s</p><pre>%s</pre><p>%s</p><pre>%s</pre>') % (
            _('Коментар товарної позиції %(line)s: %(description)s',
              line=self.id, description=self.description or self.product_id.display_name or ''),
            _('Попереднє значення:'), old or _('(порожньо)'),
            _('Нове значення:'), new or _('(порожньо)'))
        self.approval_request_id.sudo().with_context(mail_notify_force_send=False).message_post(
            body=body, author_id=self.env.user.partner_id.id, subtype_xmlid='mail.mt_note')

    def _get_seller_id(self):
        self.ensure_one()
        native = super()._get_seller_id()
        if self.approval_request_id.approval_type == 'purchase' and self.vataga_selected_supplier_id:
            # Preserve native/ERP-UA vetoes and exceptions before replacing
            # the vendor preference. Never bypass a failed native contract.
            if not native:
                return native
            if native._name != 'product.supplierinfo':
                raise UserError(_('Контракт вибору постачальника потребує перевірки в цій версії ERP-UA.'))
            line = self.with_company(self.approval_request_id.company_id)
            return line.product_id._select_seller(
                partner_id=line.vataga_selected_supplier_id, quantity=line.quantity,
                date=fields.Date.context_today(line), uom_id=line.product_uom_id)
        return native

    def _vataga_line_rfq_reason(self, check_supplier=True):
        self.ensure_one()
        reasons = line_errors(self.product_id, self.description, self.vataga_product_url, self.quantity)
        if not self.product_id:
            reasons.insert(0, _('Не вибрано товар.'))
        if self.product_id and (not self.product_uom_id or
                self.product_uom_id.category_id != self.product_id.uom_id.category_id):
            reasons.append(_('Одиниця вимірювання несумісна з товаром.'))
        if not reasons and check_supplier and not self._vataga_seller():
            reasons.append(_('Відсутній відповідний постачальник із налаштованою ціною для цієї кількості та дати.'))
        return ' '.join(reasons) or False

    @api.depends('product_id', 'description', 'vataga_product_url', 'quantity', 'product_uom_id',
                 'vataga_selected_supplier_id', 'approval_request_id.approval_type')
    @api.depends_context('uid', 'company', 'allowed_company_ids', 'tz', 'lang')
    def _compute_vataga_rfq_issue(self):
        for line in self:
            try:
                line.vataga_rfq_issue = (line._vataga_line_rfq_reason(
                    check_supplier=self.env.user.has_group('purchase.group_purchase_user'))
                                         if line.approval_request_id.approval_type == 'purchase' else False)
            except AccessError:
                line.vataga_rfq_issue = _('Недостатньо прав для перевірки постачальника.')
            except UserError as error:
                line.vataga_rfq_issue = str(error)
