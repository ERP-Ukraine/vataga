from collections import defaultdict

from odoo.addons.mrp_vataga.models.qa_serial_timing import entry, phase, timed
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.float_utils import float_compare, float_round


# Only server code can defer native automatic consumption proposals.
_TIMER_TOKEN = object()
_STAGE_TOKEN = object()


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _should_bypass_set_qty_producing(self):
        if self.env.context.get('_vataga_timer_token') is _TIMER_TOKEN:
            return True
        if self.env.context.get('_vataga_stage_token') is _STAGE_TOKEN:
            workorder = self.env['mrp.workorder'].browse(self.env.context['_vataga_stage_wo'])
            if self.raw_material_production_id:
                return self not in workorder._vataga_stage_moves()
            # Byproducts are registered at the last operation, not on a timer.
            if not workorder.is_last_unfinished_wo:
                return True
        return super()._should_bypass_set_qty_producing()


class MrpWorkorder(models.Model):
    _inherit = 'mrp.workorder'

    def button_start(self, *args, **kwargs):
        # Enterprise quality steps pass bypass=True to the native start.
        # The component and predecessor checks still apply to every entry point.
        self._vataga_assert_can_start()
        # Native start fills qty_producing with the entire remaining demand.
        # That is a timer default, not evidence that materials were consumed.
        return super(MrpWorkorder, self.with_context(_vataga_timer_token=_TIMER_TOKEN)).button_start(*args, **kwargs)

    vataga_dispatch_state = fields.Selection(
        selection=[('pending', 'Очікує попередньої операції'), ('waiting', 'Очікує компонентів'),
                   ('ready', 'Підготовлено'), ('progress', 'В процесі'),
                   ('done', 'Завершено'), ('cancel', 'Скасовано')],
        string='Готовність до роботи', compute='_compute_vataga_dispatch_state',
        search='_search_vataga_dispatch_state')

    vataga_dispatch_detail = fields.Text(string='Причина готовності', compute='_compute_vataga_dispatch_state')

    @api.depends('state', 'qty_producing', 'qty_remaining', 'blocked_by_workorder_ids.state',
                 'time_ids.date_end', 'production_id.move_raw_ids.quantity')
    def _compute_vataga_dispatch_state(self):
        cache = {}
        for workorder in self:
            details = []
            if workorder.state in ('done', 'cancel'):
                state = workorder.state
            elif workorder.state == 'progress' and any(not line.date_end for line in workorder.time_ids):
                # A running worker must retain the card and the stop action,
                # even if materials disappeared while the timer was running.
                state = 'progress'
                workorder.production_id._vataga_check_component_availability(
                    workorder.qty_producing or workorder.qty_remaining, workorder=workorder,
                    lock=False, raise_on_shortage=False, availability_cache=cache, shortage_details=details)
            elif any(previous.state not in ('done', 'cancel') for previous in workorder.blocked_by_workorder_ids):
                state = 'pending'
                details = [_('Спочатку завершіть попередню операцію: %s', ', '.join(
                    workorder.blocked_by_workorder_ids.filtered(lambda wo: wo.state not in ('done', 'cancel')).mapped('name')))]
            elif workorder.production_id.state not in ('confirmed', 'progress', 'to_close'):
                state = 'pending'
                details = [_('Виробниче замовлення ще не готове до роботи.')]
            elif workorder.production_id._vataga_check_component_availability(
                    workorder.qty_producing or workorder.qty_remaining, workorder=workorder,
                    lock=False, raise_on_shortage=False, availability_cache=cache, shortage_details=details):
                state = 'progress' if workorder.state == 'progress' else 'ready'
            else:
                state = 'waiting'
            workorder.vataga_dispatch_state = state
            workorder.vataga_dispatch_detail = '\n'.join(details)

    def _search_vataga_dispatch_state(self, operator, value):
        if operator not in ('=', '!=', 'in', 'not in'):
            raise UserError(_('Непідтримуваний фільтр готовності операції.'))
        values = set(value if operator in ('in', 'not in') else [value])
        # The caller supplies its native company/MO/assignment/center scope.
        # This is only an additional search restriction, never an ACL bypass.
        scope = self.env.context.get('vataga_dispatch_scope_domain', [])
        if any(isinstance(term, (tuple, list)) and term and term[0] == 'vataga_dispatch_state' for term in scope):
            raise UserError(_('Некоректний фільтр готовності операції.'))
        terminal = {'done', 'cancel'}
        if values <= terminal:
            # Terminal readiness is exactly the native state, including WOs of
            # closed MOs. No material calculation or historical scan is needed.
            return list(scope) + [('state', operator, value)]
        candidates = self.search(list(scope) + [('state', 'not in', sorted(terminal))])
        negative = operator in ('!=', 'not in')
        ids = candidates.filtered(lambda wo: (wo.vataga_dispatch_state in values) != negative).ids
        included_terminal = terminal - values if negative else terminal & values
        domain = [('id', 'in', ids)]
        return list(scope) + (['|', ('state', 'in', sorted(included_terminal))] + domain if included_terminal else domain)

    def _vataga_assert_can_start(self):
        self.check_access_rights('write')
        self.check_access_rule('write')
        for workorder in self:
            if any(previous.state not in ('done', 'cancel') for previous in workorder.blocked_by_workorder_ids):
                raise UserError(_('Спочатку завершіть попередню робочу операцію.'))
            workorder.production_id._vataga_check_component_availability(
                workorder.qty_producing or workorder.qty_remaining, workorder=workorder)

    def start_employee(self, *args, **kwargs):
        self._vataga_assert_can_start()
        return super().start_employee(*args, **kwargs)

    def action_shop_floor_components(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        production = self.production_id
        production.check_access_rights('read')
        production.check_access_rule('read')
        view = self.env.ref('mrp_vataga.stock_move_shop_floor_components_tree')
        return {'type': 'ir.actions.act_window', 'name': _('Компоненти — %s', production.name),
                'res_model': 'stock.move', 'view_mode': 'tree', 'views': [(view.id, 'tree')],
                'domain': [('raw_material_production_id', '=', production.id), ('state', '!=', 'cancel')],
                'target': 'new', 'context': dict(self.env.context, create=False, edit=False, delete=False)}

    def _vataga_stage_moves(self):
        self.ensure_one()
        moves = self.production_id.move_raw_ids
        ordered = self.production_id.workorder_ids.sorted(lambda wo: (wo.operation_id.sequence, wo.id))
        last = ordered[-1:] == self
        return moves.filtered(lambda move: move.workorder_id == self or (not move.workorder_id and last))

    vataga_requires_finished_lot = fields.Boolean(
        string='Потрібна партія готового виробу', compute='_compute_vataga_requires_finished_lot')

    def _vataga_lot_dependencies(self):
        # Both quality extensions are optional. Only declare registered fields.
        yield 'is_last_unfinished_wo'
        if 'check_ids' in self._fields:
            yield 'check_ids'
            check_fields = self.env[self._fields['check_ids'].comodel_name]._fields
            for name in ('measurement_matrix_required', 'x_control_stage'):
                if name in check_fields:
                    yield 'check_ids.' + name

    @api.depends(_vataga_lot_dependencies)
    def _compute_vataga_requires_finished_lot(self):
        for workorder in self:
            workorder.vataga_requires_finished_lot = workorder._vataga_requires_finished_lot()

    def _vataga_requires_finished_lot(self):
        self.ensure_one()
        if self.is_last_unfinished_wo:
            return True
        if 'check_ids' not in self._fields:
            return False
        # In .24 the work order link is the only stage information available.
        return any(
            'measurement_matrix_required' in check._fields
            and check.measurement_matrix_required
            and ('x_control_stage' not in check._fields or check.x_control_stage == 'in_process')
            for check in self.check_ids
        )

    def _vataga_check_stage_availability(self):
        for workorder in self.filtered(lambda wo: wo.state not in ('done', 'cancel')):
            workorder.production_id._vataga_check_component_availability(
                workorder.qty_producing or workorder.qty_remaining, workorder=workorder, prepared=True)

    def pre_record_production(self):
        self._vataga_check_stage_availability()
        return super().pre_record_production()

    def do_finish(self):
        self._vataga_check_stage_availability()
        return super().do_finish()

    def button_finish(self):
        self._vataga_check_stage_availability()
        return super().button_finish()


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    @timed
    def _vataga_check_component_availability(self, quantity, workorder=None, prepared=False,
                                             lock=True, raise_on_shortage=True, availability_cache=None, shortage_details=None):
        """Read native quants/reservations; never repair them or post stock here."""
        self.ensure_one()
        mode = 'write' if lock else 'read'
        self.check_access_rights(mode)
        self.check_access_rule(mode)
        if lock:
            with phase(self.env.cr, "flush.mo"):
                self.flush_recordset()
            with phase(self.env.cr, "sql.mo.for_update"):
                self.env.cr.execute('SELECT id FROM mrp_production WHERE id = %s FOR UPDATE', [self.id])
        moves = self.move_raw_ids.filtered(lambda move:
            move.state not in ('done', 'cancel') and move.product_id.type == 'product'
            and move.location_id.usage == 'internal')
        if workorder:
            due = workorder._vataga_stage_moves()
            moves = moves.filtered(lambda move: move in due or move.workorder_id.state == 'done')
        if not moves:
            return True

        Quant = self.env['stock.quant'].sudo()
        cache = availability_cache if availability_cache is not None else {}
        pools = {}
        for move in moves:
            pool_key = (move.product_id.id, move.location_id.id)
            if pool_key not in cache:
                with phase(self.env.cr, "quant.gather"):
                    cache[pool_key] = Quant._gather(move.product_id, move.location_id)
            pools[move.id] = cache[pool_key]
        quants = Quant.browse(sorted({quant.id for pool in pools.values() for quant in pool}))
        if quants and lock:
            with phase(self.env.cr, "flush.quants"):
                quants.flush_recordset(['quantity', 'reserved_quantity'])
            with phase(self.env.cr, "sql.quants.for_update"):
                self.env.cr.execute('SELECT id FROM stock_quant WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(quants.ids)])
            with phase(self.env.cr, "invalidate.quants"):
                quants.invalidate_recordset(['quantity', 'reserved_quantity'])

        def key(record):
            return (record.product_id.id, record.location_id.id, record.lot_id.id,
                    record.package_id.id, record.owner_id.id)

        own = defaultdict(float)
        for line in self.move_raw_ids.filtered(lambda move: move.state not in ('done', 'cancel')).move_line_ids:
            own[key(line)] += line.quantity_product_uom
        physical, reserved = defaultdict(float), defaultdict(float)
        for quant in quants:
            physical[key(quant)] += quant.quantity
            reserved[key(quant)] += quant.reserved_quantity
        # Native quantity includes prepared consumption. An inflated own
        # reservation must never make more than physical stock available.
        budgets = {k: max(0.0, min(qty, qty - reserved[k] + own[k])) for k, qty in physical.items()}
        shortages = []
        for move in moves.sorted(lambda m: (m.product_id.id, m.location_id.id, m.id)):
            previous_stage = workorder and move.workorder_id and move.workorder_id != workorder
            actual = (move.picked and (prepared or move.manual_consumption)) or previous_stage
            required_move_uom = move.quantity if actual else float_round(
                max(0, quantity - self.qty_produced) * move.unit_factor,
                precision_rounding=move.product_uom.rounding)
            required = move.product_uom._compute_quantity(required_move_uom, move.product_id.uom_id)
            keys = list(dict.fromkeys(key(quant) for quant in pools[move.id]))
            limits = {k: budgets[k] for k in keys}
            if move.move_orig_ids:
                # The native dependency graph only supplies completed incoming
                # move lines, minus what sibling demands have already taken.
                incoming = move._get_available_move_lines(set(), set())
                supply = {(move.product_id.id, loc.id, lot.id, package.id, owner.id): max(0, qty)
                          for (loc, lot, package, owner), qty in incoming.items()}
                limits = {k: min(budgets[k], supply.get(k, 0)) for k in keys}
            elif move.procure_method == 'make_to_order':
                limits = {k: 0 for k in keys}
            demands = [(required, keys)]
            if actual:
                # A selected lot/package/owner cannot borrow another lot's stock.
                by_key = defaultdict(float)
                for line in move.move_line_ids:
                    by_key[key(line)] += line.quantity_product_uom
                demands = [(qty, [k]) for k, qty in by_key.items() if qty > 0]
            for needed, selected in demands:
                available = sum(limits.get(k, 0) for k in selected)
                if float_compare(needed, available, precision_rounding=move.product_id.uom_id.rounding) > 0:
                    shortages.append(_('%(product)s — %(location)s: потрібно %(needed)s, доступно %(available)s %(uom)s',
                        product=move.product_id.display_name, location=move.location_id.display_name,
                        needed=needed, available=available, uom=move.product_id.uom_id.display_name))
                remaining = needed
                for k in selected:
                    take = min(remaining, limits.get(k, 0))
                    limits[k] = limits.get(k, 0) - take
                    budgets[k] = budgets.get(k, 0) - take
                    remaining -= take
        if shortage_details is not None:
            shortage_details.extend(shortages)
        if shortages and raise_on_shortage:
            raise UserError(_('Недостатньо компонентів для цієї кількості.\n%s\n'
                              'Зареєструйте фактично доступну кількість і створіть додаткове замовлення на залишок '
                              'або дочекайтеся забезпечення / завершення попереднього виробництва.') % '\n'.join(shortages))

        return not shortages

    @timed
    def pre_button_mark_done(self):
        for production in self.filtered(lambda mo: mo.state not in ('done', 'cancel')):
            production._vataga_check_component_availability(production.qty_producing or production.product_qty, prepared=True)
        with phase(self.env.cr, "MrpProduction.super.pre_button_mark_done"):
            return super().pre_button_mark_done()

    @entry
    def button_mark_done(self):
        for production in self.filtered(lambda mo: mo.state not in ('done', 'cancel')):
            production._vataga_check_component_availability(production.qty_producing or production.product_qty, prepared=True)
        with phase(self.env.cr, "MrpProduction.super.button_mark_done"):
            return super().button_mark_done()
