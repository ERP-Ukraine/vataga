from lxml import etree

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools.float_utils import float_compare


# Identity cannot be supplied through JSON/RPC. Never use a boolean context bypass.
_TOKEN = object()
_AUDIT = {'transit_sender_id', 'transit_sent_at', 'transit_receiver_id',
          'transit_received_at', 'transit_source_id', 'transit_destination_id'}


def trusted(env):
    return env.context.get('_vataga_transit_token') is _TOKEN


def prevent_active_uninstall(pickings):
    raise UserError(_('Спочатку завершіть усі переміщення в транзиті.'))


def clean_action(value):
    # Never serialize the internal capability in report/wizard action contexts.
    if isinstance(value, dict):
        return {k: clean_action(v) for k, v in value.items() if not k.startswith('_vataga_')}
    if isinstance(value, (tuple, list)):
        return [clean_action(v) for v in value]
    return value


class Warehouse(models.Model):
    _inherit = 'stock.warehouse'

    transit_out = fields.Boolean('Використовувати транзит при відправленні', default=False,
        help='Внутрішнє переміщення потребує транзиту, якщо цей прапорець увімкнено на джерелі або прапорець отримання увімкнено на складі призначення.')
    transit_in = fields.Boolean('Використовувати транзит при отриманні', default=False,
        help='Внутрішнє переміщення потребує транзиту, якщо цей прапорець увімкнено на складі призначення або прапорець відправлення увімкнено на джерелі.')

    def write(self, vals):
        if {'transit_out', 'transit_in'}.intersection(vals) and not self.env.user.has_group('stock.group_stock_manager'):
            raise AccessError(_('Налаштовувати транзит може лише адміністратор складу.'))
        return super().write(vals)

    def _transit_managers(self):
        self.ensure_one()
        # ERP UA l10n_ua_stock_reports: confirmed against staging metadata and
        # actual assignments. Employee responsibility and warehouse access are
        # independent. Never match a user by employee name or email.
        return self.sudo().materially_responsible_employee_id.user_id.filtered('active')


class PickingType(models.Model):
    _inherit = 'stock.picking.type'

    # Native Odoo 17 has no reverse picking relation. A domain-based reverse
    # relation keeps record-rule evaluation live, without cached lists of IDs.
    transit_picking_ids = fields.One2many('stock.picking', 'picking_type_id', readonly=True,
                                         string='Документи для перевірки доступу транзиту')


class Picking(models.Model):
    _inherit = 'stock.picking'

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type == 'form':
            # Freeze the final combined form, including ERP UA / Studio fields
            # and both location widgets selected by different stock groups.
            # The modifier is evaluated per document, so cached views remain
            # valid for ordinary transfers and drafts as well.
            if not arch.xpath(".//field[@name='transit_sent_at'][not(ancestor::field)]"):
                etree.SubElement(arch, 'field', name='transit_sent_at', invisible='1')
            editable = {'move_line_ids', 'message_follower_ids',
                        'message_main_attachment_id', 'activity_ids'}
            for node in arch.xpath('.//field[not(ancestor::field)]'):
                name = node.get('name')
                field = self._fields.get(name)
                if field and not field.readonly and name not in editable:
                    previous = node.get('readonly', 'False')
                    node.set('readonly', '(%s) or transit_sent_at' % previous)
        return arch, view

    state = fields.Selection(selection_add=[('transit', 'В транзиті'), ('done',)],
                             ondelete={'transit': prevent_active_uninstall})
    transit_required = fields.Boolean('Потрібен транзит', compute='_compute_transit_required')
    transit_sender_id = fields.Many2one('res.users', 'Відправник', readonly=True, copy=False)
    transit_sent_at = fields.Datetime('Відправлено в транзит', readonly=True, copy=False)
    transit_receiver_id = fields.Many2one('res.users', 'Отримувач', readonly=True, copy=False)
    transit_received_at = fields.Datetime('Отримано з транзиту', readonly=True, copy=False)
    transit_source_id = fields.Many2one('stock.warehouse', 'Склад відправлення', readonly=True, copy=False)
    transit_destination_id = fields.Many2one('stock.warehouse', 'Склад отримання', readonly=True, copy=False)
    transit_can_send = fields.Boolean(compute='_compute_transit_permissions')
    transit_can_receive = fields.Boolean(compute='_compute_transit_permissions')

    @api.depends('picking_type_code', 'location_id.warehouse_id.transit_out',
                 'location_dest_id.warehouse_id.transit_in', 'transit_sent_at')
    def _compute_transit_required(self):
        for p in self:
            p.transit_required = bool(p.transit_sent_at or (
                p.picking_type_code == 'internal' and (
                    p.location_id.warehouse_id.transit_out or p.location_dest_id.warehouse_id.transit_in)))

    @api.depends('move_type', 'move_ids.state', 'move_ids.picking_id', 'transit_sent_at')
    def _compute_state(self):
        super()._compute_state()
        for p in self:
            if p.transit_sent_at and p.state not in ('done', 'cancel'):
                p.state = 'transit'

    def _transit_admin(self):
        return self.env.user.has_group('stock.group_stock_manager')

    def _transit_sender_allowed(self):
        self.ensure_one()
        field = self.env.user._fields.get('x_allowed_warehouse_ids')
        return self._transit_admin() or bool(
            field and field.type in ('many2many', 'one2many') and field.comodel_name == 'stock.warehouse'
            and self.location_id.warehouse_id in self.env.user.sudo().x_allowed_warehouse_ids)

    def _transit_receiver_allowed(self):
        self.ensure_one()
        if self._transit_admin():
            return True
        if not self.transit_destination_id or self.transit_sender_id == self.env.user:
            return False
        return self.env.user in self.transit_destination_id._transit_managers()

    @api.depends_context('uid')
    @api.depends('transit_required', 'state', 'transit_sender_id', 'transit_destination_id')
    def _compute_transit_permissions(self):
        for p in self:
            p.transit_can_send = p.transit_required and p.state == 'assigned' and p._transit_sender_allowed()
            try:
                p.transit_can_receive = p.state == 'transit' and p._transit_receiver_allowed()
            except UserError:
                p.transit_can_receive = False

    def _transit_lock(self):
        if not self:
            return
        self.check_access_rights('write')
        self.check_access_rule('write')
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM stock_picking WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
        self.invalidate_recordset()

    def _transit_check_sender(self):
        if self._transit_trusted():
            return
        for p in self.filtered('transit_required'):
            if not p._transit_sender_allowed():
                raise AccessError(_('Комплектувати та відправляти товар може лише користувач з доступом до складу-джерела.'))

    def _transit_check_mutation(self):
        if self._transit_trusted():
            return
        self = self.filtered('transit_required')
        if not self:
            return
        self._transit_lock()
        if any(self.mapped('transit_sent_at')):
            raise UserError(_('Відправлене переміщення заблоковано. Скасування, зміна товарів і зняття резерву заборонені.'))
        self._transit_check_sender()

    def _transit_check_done(self):
        if not self._transit_trusted() and any(self.mapped('transit_required')):
            raise UserError(_('Потрібні відправлення в транзит та підтвердження отримання.'))

    def _transit_trusted(self):
        return trusted(self.env) and set(self.ids).issubset(self.env.context.get('_vataga_transit_ids', ()))

    @api.model_create_multi
    def create(self, vals_list):
        if not trusted(self.env):
            for vals in vals_list:
                if any(vals.get(key) for key in _AUDIT) or vals.get('state') == 'transit':
                    raise AccessError(_('Службові поля транзиту змінюються лише відповідними діями.'))
                vals.update(dict.fromkeys(_AUDIT, False))
        return super().create(vals_list)

    def write(self, vals):
        if not self._transit_trusted():
            if vals.get('state') == 'done':
                self._transit_check_done()
            if _AUDIT.intersection(vals) or vals.get('state') == 'transit':
                raise AccessError(_('Службові поля транзиту змінюються лише відповідними діями.'))
            self.filtered('transit_required')._transit_lock()
            if any(self.mapped('transit_sent_at')) and set(vals) - {
                    'message_follower_ids', 'message_main_attachment_id', 'activity_ids'}:
                # The standard form saves an editable One2many through the
                # picking, not through a direct stock.move.line.write RPC.
                commands = vals.get('move_line_ids', [])
                receipt_edit = (
                    len(self) == 1 and set(vals) == {'move_line_ids'} and commands
                    and self.state == 'transit' and self._transit_receiver_allowed()
                    and all(len(command) == 3 and command[0] == 1
                            and command[1] in self.move_line_ids.ids
                            and isinstance(command[2], dict)
                            and set(command[2]) == {'transit_received_qty'}
                            for command in commands))
                # Enterprise Barcode calls _setUser before Validate. It claims
                # the document for the current operator, without touching stock.
                # Only the already-authorized receiver may claim it for themself.
                barcode_claim = (
                    len(self) == 1 and self.state == 'transit'
                    and set(vals) == {'user_id'} and vals['user_id'] == self.env.uid
                    and self._transit_receiver_allowed())
                if not (receipt_edit or barcode_claim):
                    raise UserError(_('Відправлене переміщення заблоковано для редагування.'))
        return super().write(vals)

    def unlink(self):
        self._transit_check_mutation()
        return super().unlink()

    def action_assign(self):
        self._transit_check_mutation()
        return super().action_assign()

    def do_unreserve(self):
        self._transit_check_mutation()
        return super().do_unreserve()

    def action_cancel(self):
        self._transit_check_mutation()
        return super().action_cancel()

    def button_validate(self):
        if len(self) == 1 and self.transit_required:
            # Enterprise Barcode's Validate button must lead to the two-stage
            # form. Returning an action never sends, receives or releases stock.
            self.check_access_rights('read')
            self.check_access_rule('read')
            return {
                'type': 'ir.actions.act_window',
                'name': _('Транзит переміщення'),
                'res_model': 'stock.picking', 'res_id': self.id,
                'views': [(self.env.ref('stock.view_picking_form').id, 'form')],
                'target': 'current',
            }
        self._transit_check_done()
        return super().button_validate()

    def _action_done(self):
        self._transit_check_done()
        return super()._action_done()

    def action_send_transit(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._transit_lock()
            self._transit_check_sender()
            if not self.transit_required or self.state != 'assigned' or self.transit_sent_at:
                raise UserError(_('Відправлення можливе лише для готового переміщення, що потребує транзиту.'))
            source, dest = self.location_id.warehouse_id, self.location_dest_id.warehouse_id
            if not source or not dest or source.company_id != dest.company_id:
                raise UserError(_('Потрібні склад-джерело та склад-отримувач однієї компанії.'))
            missing_manager = not dest._transit_managers()
            if missing_manager and not self._transit_admin():
                raise UserError(_('На складі отримання не призначено відповідального, пов’язаного з активним користувачем. '
                                  'Відправлення заблоковано. Зверніться до адміністратора складу.'))
            self._check_internal_move_locations()
            self._sanity_check()
            moves = self.move_ids.filtered(lambda m: m.state != 'cancel')
            if not moves or any(m.state != 'assigned' or m.product_id.type != 'product'
                                or float_compare(m.quantity, m.product_uom_qty,
                                                 precision_rounding=m.product_uom.rounding) != 0 for m in moves):
                raise UserError(_('Повністю зарезервуйте заплановану кількість складських товарів. '
                                  'Часткове відправлення потребує окремого погодження.'))
            lines = moves.move_line_ids
            if not lines or any(l.quantity <= 0 or l.location_id.should_bypass_reservation() for l in lines):
                raise UserError(_('Усі відправлені товари мають бути зарезервовані на джерелі.'))
            if any(l.location_id.warehouse_id != source or l.location_dest_id.warehouse_id != dest for l in lines):
                raise UserError(_('Локації рядків мають належати складам переміщення.'))
            internal = self.with_context(_vataga_transit_token=_TOKEN, _vataga_transit_ids=tuple(self.ids))
            internal.move_ids.write({'picked': True})
            for line in internal.move_line_ids:
                line.write({'transit_sent_qty': line.quantity, 'transit_received_qty': 0})
            internal.write({'transit_sender_id': self.env.uid, 'transit_sent_at': fields.Datetime.now(),
                            'transit_source_id': source.id, 'transit_destination_id': dest.id})
            internal.move_line_ids._transit_check_quant_floor()
            self.message_post(body=_('Товар відправлено в транзит. Резерв збережено на складі-джерелі.'))
            if missing_manager:
                self.message_post(body=_('На складі отримання немає відповідального з активним обліковим записом. '
                                         'Отримання може підтвердити лише адміністратор складу.'))
        return True

    def action_receive_transit(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._transit_lock()
            if self.state != 'transit' or self.transit_received_at:
                raise UserError(_('Підтвердження можливе лише після відправлення в транзит.'))
            if not self._transit_receiver_allowed():
                raise AccessError(_('Отримання підтверджує відповідальний менеджер складу-отримувача. Відправник не може підтвердити отримання.'))
            for line in self.move_line_ids:
                if float_compare(line.transit_received_qty, line.transit_sent_qty,
                                 precision_rounding=line.product_uom_id.rounding):
                    raise UserError(_('Отримана кількість відрізняється від відправленої. '
                                      'Часткове отримання та урегулювання розбіжностей поки не погоджено. '
                                      'Переміщення залишається в транзиті. Зверніться до адміністратора складу.'))
            internal = self.with_context(_vataga_transit_token=_TOKEN, _vataga_transit_ids=tuple(self.ids),
                                         _vataga_receiving_ids=tuple(self.ids))
            result = super(Picking, internal).button_validate()
            if internal.state != 'done':
                raise UserError(_('Проведення потребує додаткових дій. Виконайте перевірки якості та інші обов’язкові перевірки до підтвердження.'))
            internal.write({'transit_receiver_id': self.env.uid, 'transit_received_at': fields.Datetime.now()})
            self.message_post(body=_('Отримання підтверджено. Переміщення виконано.'))
        return clean_action(result)


class ReturnPicking(models.TransientModel):
    _inherit = 'stock.return.picking'

    def _create_returns(self):
        # The native wizard checks state in its writable computed defaults.
        # Prefilled RPC values can skip that computation; enforce it again at
        # the stock action, serialized against sending/receiving the original.
        pickings = self.picking_id.filtered('transit_required')
        pickings._transit_lock()
        if any(p.state != 'done' for p in pickings):
            raise UserError(_('Повернення з транзиту заборонено. '
                              'Спочатку підтвердьте повне отримання переміщення.'))
        return super()._create_returns()


class Move(models.Model):
    _inherit = 'stock.move'

    def _action_assign(self, force_qty=False):
        # Receipt can trigger automatic reservation for unrelated outbound
        # documents. Defer transit preparation to an authorized source user;
        # do not fail an otherwise valid receipt or lend its capability onward.
        moves = self.filtered(lambda m: not m.picking_id.transit_required or (
            not m.picking_id.transit_sent_at and m.picking_id._transit_sender_allowed()))
        return super(Move, moves)._action_assign(force_qty=force_qty)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.setdefault('picking_id', self.env.context.get('default_picking_id', False))
        picks = self.env['stock.picking'].browse([v['picking_id'] for v in vals_list if v.get('picking_id')])
        # Creation of a document remains governed by existing ACLs.
        if not picks._transit_trusted():
            picks.filtered('transit_required')._transit_lock()
            if any(picks.mapped('transit_sent_at')):
                raise UserError(_('Не можна додавати товари до відправленого переміщення.'))
        if any(v.get('state', self.env.context.get('default_state')) == 'done' for v in vals_list):
            picks._transit_check_done()
        return super().create(vals_list)

    def write(self, vals):
        picks = self.picking_id | self.env['stock.picking'].browse(vals.get('picking_id', []))
        if vals.get('state') == 'done':
            picks._transit_check_done()
        picks._transit_check_mutation()
        return super().write(vals)

    def unlink(self):
        self.picking_id._transit_check_mutation()
        return super().unlink()

    def _action_done(self, cancel_backorder=False):
        self.picking_id._transit_check_done()
        return super()._action_done(cancel_backorder=cancel_backorder)

    def _action_cancel(self):
        self.picking_id._transit_check_mutation()
        return super()._action_cancel()

    def _do_unreserve(self):
        self.picking_id._transit_check_mutation()
        return super()._do_unreserve()


class MoveLine(models.Model):
    _inherit = 'stock.move.line'

    transit_sent_qty = fields.Float('Фактично відправлено', digits='Product Unit of Measure', readonly=True, copy=False)
    transit_received_qty = fields.Float('Фактично отримано', digits='Product Unit of Measure', copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        if not trusted(self.env):
            for vals in vals_list:
                vals.setdefault('picking_id', self.env.context.get('default_picking_id', False))
                vals.setdefault('move_id', self.env.context.get('default_move_id', False))
                if vals.get('transit_sent_qty') or vals.get('transit_received_qty'):
                    raise AccessError(_('Кількості транзиту реєструються після відправлення.'))
                vals.update(transit_sent_qty=0, transit_received_qty=0)
                picks = self.env['stock.picking'].browse(vals.get('picking_id', []))
                picks |= self.env['stock.move'].browse(vals.get('move_id', [])).picking_id
                picks._transit_check_mutation()
        return super().create(vals_list)

    def write(self, vals):
        picks = self.picking_id | self.move_id.picking_id
        picks |= self.env['stock.picking'].browse(vals.get('picking_id', []))
        picks |= self.env['stock.move'].browse(vals.get('move_id', [])).picking_id
        if not picks._transit_trusted():
            if set(vals) == {'transit_received_qty'}:
                picks._transit_lock()
                if vals['transit_received_qty'] < 0 or any(
                        p.state != 'transit' or not p._transit_receiver_allowed() for p in picks) or not picks:
                    raise AccessError(_('Фактично отриману кількість зазначає менеджер складу-отримувача під час транзиту.'))
            else:
                if {'transit_sent_qty', 'transit_received_qty'}.intersection(vals):
                    raise AccessError(_('Відправлену кількість змінювати заборонено.'))
                picks._transit_check_mutation()
        return super().write(vals)

    def unlink(self):
        (self.picking_id | self.move_id.picking_id)._transit_check_mutation()
        return super().unlink()

    def _action_done(self):
        (self.picking_id | self.move_id.picking_id)._transit_check_done()
        return super()._action_done()

    def _transit_check_quant_floor(self):
        for line in self:
            quants = self.env['stock.quant'].sudo()._gather(
                line.product_id, line.location_id, lot_id=line.lot_id,
                package_id=line.package_id, owner_id=line.owner_id, strict=True)
            quants = quants.filtered(lambda q: q.lot_id == line.lot_id)
            if not quants:
                raise UserError(_('Відсутній складський резерв відправленого товару.'))
            quants._transit_check_floor()


class Quant(models.Model):
    _inherit = 'stock.quant'

    def _transit_locked_lines(self):
        self.ensure_one()
        return self.env['stock.move.line'].sudo().search([
            ('product_id', '=', self.product_id.id), ('location_id', '=', self.location_id.id),
            ('lot_id', '=', self.lot_id.id), ('package_id', '=', self.package_id.id),
            ('owner_id', '=', self.owner_id.id), ('picking_id.transit_sent_at', '!=', False),
            ('state', 'not in', ('done', 'cancel'))])

    def write(self, vals):
        if {'product_id', 'location_id', 'lot_id', 'package_id', 'owner_id'}.intersection(vals):
            for q in self:
                changed = any(q[key].id != (vals[key] or False) for key in (
                    'product_id', 'location_id', 'lot_id', 'package_id', 'owner_id') if key in vals)
                if changed and q._transit_locked_lines():
                    raise UserError(_('Не можна змінювати реквізити залишку, що перебуває у транзиті.'))
        return super().write(vals)

    def unlink(self):
        # A nonzero transit floor would disappear with the quant.
        if any(q.quantity or q.reserved_quantity for q in self):
            for q in self:
                if (q.quantity or q.reserved_quantity) and q._transit_locked_lines():
                    raise UserError(_('Не можна видаляти залишок, зарезервований у транзиті.'))
        return super().unlink()

    def _transit_check_floor(self):
        for quant in self:
            domain = [('product_id', '=', quant.product_id.id), ('location_id', '=', quant.location_id.id),
                      ('lot_id', '=', quant.lot_id.id), ('package_id', '=', quant.package_id.id),
                      ('owner_id', '=', quant.owner_id.id), ('picking_id.transit_sent_at', '!=', False),
                      ('state', 'not in', ('done', 'cancel'))]
            if trusted(self.env):
                domain.append(('picking_id', 'not in', self.env.context.get('_vataga_receiving_ids', ())))
            lines = self.env['stock.move.line'].sudo().search(domain)
            if not lines:
                continue
            quants = self.sudo()._gather(quant.product_id, quant.location_id, lot_id=quant.lot_id,
                                        package_id=quant.package_id, owner_id=quant.owner_id, strict=True)
            # Native _gather(strict=True) also includes lot-less quants. Transit
            # protection must never borrow stock/reservation from another lot.
            quants = quants.filtered(lambda q: q.lot_id == quant.lot_id)
            quants.flush_recordset()
            self.env.cr.execute('SELECT id FROM stock_quant WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(quants.ids)])
            quants.invalidate_recordset()
            floor = sum(l.product_uom_id._compute_quantity(l.transit_sent_qty, l.product_id.uom_id) for l in lines)
            if any(float_compare(sum(quants.mapped(field)), floor,
                                 precision_rounding=quant.product_id.uom_id.rounding) < 0
                   for field in ('quantity', 'reserved_quantity')):
                raise UserError(_('Товар зарезервовано у транзиті. Його повторна видача або зняття резерву заборонені.'))

    @api.constrains('quantity', 'reserved_quantity', 'product_id', 'location_id', 'lot_id', 'package_id', 'owner_id')
    def _check_transit_reservation(self):
        self._transit_check_floor()
