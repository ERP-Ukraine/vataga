import json
import logging
import threading
import time

from odoo import api, fields, models


_logger = logging.getLogger(__name__)


class ProductProduct(models.Model):
    _inherit = 'product.product'

    product_analytic_ids = fields.One2many('product.analytic', 'product_id')
    account_analytic_ids = fields.Many2many(comodel_name='account.analytic.account')

    def write(self, vals):
        res = super().write(vals)
        if vals.get('name') or vals.get('default_code'):
            self.product_analytic_ids._update_product_fields_translations()
        return res


class ProductAnalytic(models.Model):
    _name = 'product.analytic'
    _description = 'Product Analytic'
    _sql_constraints = [
        (
            'product_and_seller_uniq',
            'unique(product_id, sale_contract_id)',
            'This product is already linked to the selected analytic account.',
        )
    ]
    name = fields.Char(translate=True)
    product_id = fields.Many2one('product.product', required=True, ondelete='cascade')
    sale_contract_id = fields.Many2one(
        'account.analytic.account', required=True, ondelete='cascade'
    )
    need_to_purchase_ids = fields.One2many(
        'sale.order.line.purchase', 'product_analytic_id'
    )
    demand = fields.Float(compute='_compute_numbers', store=True)
    in_invoice = fields.Float(compute='_compute_numbers', store=True)
    closed = fields.Float(compute='_compute_numbers', store=True, group_operator='avg')
    comment = fields.Char(
        related='sale_contract_id.seller_analytic_comment',
        store=True,
        group_operator='max',
    )
    product_name = fields.Char('Product Name', translate=True)

    category_name = fields.Char('Category', related='product_id.categ_id.name', store=True)
    manager_name = fields.Char('Manager', related='product_id.responsible_id.name', store=True)
    ua_sale_contract_ids = fields.Many2many(
        comodel_name='l10n_ua.contract',
        relation='sale_contract_rel',
        compute='_compute_ua_sale_contract_ids',
        store=True,
    )
    ua_purchase_contract_ids = fields.Many2many(
        comodel_name='l10n_ua.contract',
        relation='purchase_contract_rel',
        compute='_compute_ua_purchase_contract_ids',
        store=True,
    )
    account_move_ids = fields.Many2many(
        comodel_name='account.move', compute='_compute_account_move_ids', store=True
    )

    kit_bom_ids = fields.Many2many(comodel_name='mrp.bom', compute='_compute_kit_bom_ids', store=True)

    @api.model
    def web_read_group(
        self,
        domain,
        fields,
        groupby,
        limit=None,
        offset=0,
        orderby=False,
        lazy=True,
    ):
        if not self.env.context.get('profile_demand_pivot'):
            return super().web_read_group(
                domain,
                fields,
                groupby,
                limit=limit,
                offset=offset,
                orderby=orderby,
                lazy=lazy,
            )

        query_durations = []
        current_thread = threading.current_thread()
        query_hooks = getattr(current_thread, 'query_hooks', None)
        owns_query_hooks = query_hooks is None
        if owns_query_hooks:
            query_hooks = []
            current_thread.query_hooks = query_hooks

        def query_hook(cr, query, params, start, context):
            def record_duration(delay):
                query_durations.append(delay)

            return record_duration

        query_hooks.append(query_hook)
        started_at = time.perf_counter()
        try:
            result = super().web_read_group(
                domain,
                fields,
                groupby,
                limit=limit,
                offset=offset,
                orderby=orderby,
                lazy=lazy,
            )
        finally:
            rpc_duration = time.perf_counter() - started_at
            query_hooks.remove(query_hook)
            if owns_query_hooks and not query_hooks:
                del current_thread.query_hooks

        groups = result.get('groups', [])
        normalized_groupby = [
            groupby_spec.split(':', 1)[0].split('.', 1)[0]
            for groupby_spec in groupby
        ]

        def relational_id(group, field_name):
            value = group.get(field_name)
            if isinstance(value, (list, tuple)):
                return value[0]
            return value

        product_ids = {
            relational_id(group, 'product_id')
            for group in groups
            if relational_id(group, 'product_id')
        }
        contract_ids = {
            relational_id(group, 'sale_contract_id')
            for group in groups
            if relational_id(group, 'sale_contract_id')
        }
        sql_duration = sum(query_durations)
        metrics = {
            'web_read_group_ms': round(rpc_duration * 1000, 2),
            'sql_ms': round(sql_duration * 1000, 2),
            'sql_max_ms': round(max(query_durations, default=0) * 1000, 2),
            'sql_queries': len(query_durations),
            'orm_non_sql_ms': round(
                max(0, rpc_duration - sql_duration) * 1000,
                2,
            ),
            'product_analytic_records': sum(
                group.get('__count', 0) for group in groups
            ),
            'product_groups': (
                len(product_ids) if 'product_id' in normalized_groupby else 0
            ),
            'contract_groups': (
                len(contract_ids)
                if 'sale_contract_id' in normalized_groupby
                else 0
            ),
            'returned_cells': (
                len(groups)
                if {
                    'product_id',
                    'sale_contract_id',
                }.issubset(normalized_groupby)
                else 0
            ),
            'returned_groups': len(groups),
            'response_json_bytes': len(
                json.dumps(
                    result,
                    ensure_ascii=False,
                    default=str,
                ).encode('utf-8')
            ),
            'groupby': groupby,
            'active_measures': fields,
        }
        _logger.info(
            'Demand pivot server profile: %s',
            json.dumps(metrics, ensure_ascii=False),
        )
        return result

    @api.depends('product_id')
    def _compute_kit_bom_ids(self):
        for product_analytic in self:
            product_analytic.kit_bom_ids = self.env['mrp.bom'].search(
                [
                    ('bom_line_ids.product_id', '=', product_analytic.product_id.id),
                    ('type', '=', 'phantom'),
                ]
            )

    @api.model
    def _recompute_kit_bom_ids_for_products(self, products):
        if products:
            self.sudo().search([('product_id', 'in', products.ids)])._compute_kit_bom_ids()
        return True

    @api.model
    def _get_kit_bom_backfill_domain(self):
        component_products = self.env['mrp.bom'].sudo().search(
            [('type', '=', 'phantom')]
        ).bom_line_ids.product_id
        return [
            '|',
            ('product_id', 'in', component_products.ids),
            ('kit_bom_ids', '!=', False),
        ]

    @api.model
    def _count_stale_kit_bom_ids(self, domain=None, batch_size=500):
        domain = domain or self._get_kit_bom_backfill_domain()
        bom_model = self.env['mrp.bom'].sudo()
        last_id = 0
        mismatch_count = 0
        while True:
            product_analytics = self.sudo().search(
                domain + [('id', '>', last_id)],
                order='id',
                limit=batch_size,
            )
            if not product_analytics:
                break
            for product_analytic in product_analytics:
                expected_boms = bom_model.search(
                    [
                        ('type', '=', 'phantom'),
                        ('bom_line_ids.product_id', '=', product_analytic.product_id.id),
                    ]
                )
                if set(product_analytic.kit_bom_ids.ids) != set(expected_boms.ids):
                    mismatch_count += 1
            last_id = product_analytics[-1].id
        return mismatch_count

    @api.model
    def _recompute_stale_kit_bom_ids(self, batch_size=500):
        domain = self._get_kit_bom_backfill_domain()
        bom_model = self.env['mrp.bom'].sudo()
        last_id = 0
        checked = 0
        mismatch_count = 0
        updated_count = 0
        while True:
            product_analytics = self.sudo().search(
                domain + [('id', '>', last_id)],
                order='id',
                limit=batch_size,
            )
            if not product_analytics:
                break
            stale_product_analytics = product_analytics.browse()
            for product_analytic in product_analytics:
                checked += 1
                expected_boms = bom_model.search(
                    [
                        ('type', '=', 'phantom'),
                        ('bom_line_ids.product_id', '=', product_analytic.product_id.id),
                    ]
                )
                if set(product_analytic.kit_bom_ids.ids) != set(expected_boms.ids):
                    mismatch_count += 1
                    stale_product_analytics |= product_analytic
            if stale_product_analytics:
                stale_product_analytics._compute_kit_bom_ids()
                updated_count += len(stale_product_analytics)
            last_id = product_analytics[-1].id
        remaining_mismatch_count = self._count_stale_kit_bom_ids(
            domain=domain, batch_size=batch_size
        )
        return {
            'checked': checked,
            'mismatch_count': mismatch_count,
            'updated_count': updated_count,
            'remaining_mismatch_count': remaining_mismatch_count,
        }

    def _get_invoice_kit_parent_boms(self):
        self.ensure_one()
        return self.env['mrp.bom'].search(
            [
                ('bom_line_ids.product_id', '=', self.product_id.id),
                ('type', '=', 'phantom'),
            ]
        )

    def _has_sale_contract_in_distribution(self, record):
        self.ensure_one()
        if 'analytic_distribution' not in record._fields:
            return False
        analytic_distribution = record.analytic_distribution or {}
        sale_contract_id = str(self.sale_contract_id.id)
        for key in analytic_distribution:
            if sale_contract_id in str(key).split(','):
                return True
        return False

    @api.model
    def _recompute_demand_allocations(self, domain=None, batch_size=500, dry_run=True):
        """Recalculate existing rows only; caller owns the transaction/commit.

        Dry runs roll back every report write using a savepoint. No source
        document, BOM, demand line or report row is created by this operation.
        An unexpected change to demand aborts the whole operation.
        """
        if batch_size <= 0:
            raise ValueError('batch_size must be positive')
        self.env.flush_all()
        report_fields = ['in_invoice', 'closed']
        if 'qty_received' in self._fields:
            report_fields.append('qty_received')
        result = {'checked': 0, 'changed': 0, 'dry_run': dry_run, 'last_id': 0}

        class DryRunRollback(Exception):
            pass

        try:
            with self.env.cr.savepoint():
                while True:
                    rows = self.with_context(active_test=False).search(
                        list(domain or []) + [('id', '>', result['last_id'])],
                        order='id', limit=batch_size,
                    )
                    if not rows:
                        break
                    before = {row.id: (row.demand, tuple(row[f] for f in report_fields))
                              for row in rows}
                    rows._compute_numbers()
                    if 'qty_received' in self._fields:
                        rows._compute_qty_received()
                    rows._compute_account_move_ids()
                    for row in rows:
                        demand, quantities = before[row.id]
                        if row.demand != demand:
                            raise ValueError('Demand changed for report row %s; aborting' % row.id)
                        result['changed'] += quantities != tuple(row[f] for f in report_fields)
                    result['checked'] += len(rows)
                    result['last_id'] = rows[-1].id
                    # Bound the ORM cache; keep all batches in one transaction.
                    self.env.flush_all()
                    self.env.invalidate_all()
                if dry_run:
                    raise DryRunRollback()
        except DryRunRollback:
            pass
        _logger.info('Demand allocation recalculation: %s', result)
        return result

    def _has_related_sale_contract(self, line):
        self.ensure_one()
        return bool(line._get_demand_contract_share(self.sale_contract_id))

    def _get_related_invoice_move_lines(self):
        self.ensure_one()
        parent_kit_boms = self._get_invoice_kit_parent_boms()
        kit_products = (
            parent_kit_boms.product_id
            + parent_kit_boms.product_tmpl_id.product_variant_ids
        )
        invoice_lines = self.env['account.move.line'].search(
            [
                ('product_id', 'in', (self.product_id + kit_products).ids),
                ('move_id.state', '=', 'posted'),
                ('move_id.move_type', 'in', ['in_invoice', 'in_refund']),
            ]
        )
        return invoice_lines.filtered(
            lambda line: self._has_related_sale_contract(line)
        )

    def _get_related_invoice_moves(self):
        self.ensure_one()
        return self._get_related_invoice_move_lines().mapped('move_id')

    @api.depends(
        'product_id',
        'sale_contract_id.demand_move_line_ids',
        'sale_contract_id.demand_move_line_ids.analytic_distribution',
        'sale_contract_id.demand_move_line_ids.product_id',
        'sale_contract_id.demand_move_line_ids.move_type',
        'sale_contract_id.demand_move_line_ids.move_id',
        'sale_contract_id.demand_move_line_ids.move_id.state',
        'sale_contract_id.demand_move_line_ids.move_id.move_type',
        'sale_contract_id.demand_move_line_ids.move_id.seller_contract_id',
        'kit_bom_ids',
    )
    def _compute_account_move_ids(self):
        for product_analytic in self:
            product_analytic.account_move_ids = (
                product_analytic._get_related_invoice_moves()
            )

    def _get_related_purchase_contract_lines(self):
        self.ensure_one()
        parent_kit_boms = self._get_invoice_kit_parent_boms()
        kit_products = (
            parent_kit_boms.product_id
            + parent_kit_boms.product_tmpl_id.product_variant_ids
        )
        purchase_line_model = self.env['purchase.order.line']
        domain = [
            ('product_id', 'in', (self.product_id + kit_products).ids),
            ('order_id.state', 'in', ['purchase', 'done']),
            ('order_id.ua_contract_id', '!=', False),
        ]
        if 'seller_contract_id' in purchase_line_model._fields:
            domain.append(('seller_contract_id', '=', self.sale_contract_id.id))
        else:
            domain.append(('order_id.seller_contract_id', '=', self.sale_contract_id.id))
        return purchase_line_model.search(domain)

    @api.model
    def _count_stale_ua_purchase_contract_ids(self, domain=None, batch_size=500):
        domain = domain or [('sale_contract_id', '!=', False)]
        last_id = 0
        mismatch_count = 0
        while True:
            product_analytics = self.sudo().search(
                domain + [('id', '>', last_id)],
                order='id',
                limit=batch_size,
            )
            if not product_analytics:
                break
            for product_analytic in product_analytics:
                expected_contracts = (
                    product_analytic._get_related_purchase_contract_lines()
                    .mapped('order_id.ua_contract_id')
                )
                if set(product_analytic.ua_purchase_contract_ids.ids) != set(expected_contracts.ids):
                    mismatch_count += 1
            last_id = product_analytics[-1].id
        return mismatch_count

    @api.model
    def _recompute_stale_ua_purchase_contract_ids(self, batch_size=500):
        domain = [('sale_contract_id', '!=', False)]
        last_id = 0
        checked = 0
        mismatch_count = 0
        updated_count = 0
        while True:
            product_analytics = self.sudo().search(
                domain + [('id', '>', last_id)],
                order='id',
                limit=batch_size,
            )
            if not product_analytics:
                break
            stale_product_analytics = product_analytics.browse()
            for product_analytic in product_analytics:
                checked += 1
                expected_contracts = (
                    product_analytic._get_related_purchase_contract_lines()
                    .mapped('order_id.ua_contract_id')
                )
                if set(product_analytic.ua_purchase_contract_ids.ids) != set(expected_contracts.ids):
                    mismatch_count += 1
                    stale_product_analytics |= product_analytic
            if stale_product_analytics:
                stale_product_analytics._compute_ua_purchase_contract_ids()
                updated_count += len(stale_product_analytics)
            last_id = product_analytics[-1].id
        remaining_mismatch_count = self._count_stale_ua_purchase_contract_ids(
            domain=domain, batch_size=batch_size
        )
        return {
            'checked': checked,
            'mismatch_count': mismatch_count,
            'updated_count': updated_count,
            'remaining_mismatch_count': remaining_mismatch_count,
        }

    @api.depends('need_to_purchase_ids.order_line_id.order_id.ua_contract_id')
    def _compute_ua_sale_contract_ids(self):
        for product_analytic in self:
            product_analytic.ua_sale_contract_ids = (
                product_analytic.need_to_purchase_ids.order_line_id.order_id.mapped(
                    'ua_contract_id'
                )
            )

    @api.depends(
        'product_id',
        'sale_contract_id',
        'sale_contract_id.seller_purchase_ids.state',
        'sale_contract_id.seller_purchase_ids.ua_contract_id',
        'sale_contract_id.seller_purchase_ids.order_line.product_id',
        'kit_bom_ids',
    )
    def _compute_ua_purchase_contract_ids(self):
        for product_analytic in self:
            product_analytic.ua_purchase_contract_ids = (
                product_analytic._get_related_purchase_contract_lines()
                .mapped('order_id.ua_contract_id')
            )

    @api.depends(
        'sale_contract_id.demand_move_line_ids.product_id',
        'sale_contract_id.demand_move_line_ids.quantity',
        'sale_contract_id.demand_move_line_ids.analytic_distribution',
        'sale_contract_id.demand_move_line_ids.product_uom_id',
        'sale_contract_id.demand_move_line_ids.move_id.move_type',
        'sale_contract_id.demand_move_line_ids.move_id.state',
        'need_to_purchase_ids',
        'need_to_purchase_ids.product_qty',
        'kit_bom_ids',
    )
    def _compute_numbers(self):
        for product_analytic in self:
            product_analytic.demand = sum(
                product_analytic.need_to_purchase_ids.mapped('product_qty')
            )

            product_seller_line_ids = (
                product_analytic.sale_contract_id.demand_move_line_ids.filtered(
                    lambda line: line.move_id.state == 'posted'
                    and line.product_id == product_analytic.product_id and line.move_type == 'in_invoice'
                )
            )
            product_seller_refund_line_ids = (
                product_analytic.sale_contract_id.demand_move_line_ids.filtered(
                    lambda line: line.move_id.state == 'posted'
                    and line.product_id == product_analytic.product_id
                    and line.move_type == 'in_refund'
                )
            )
            total_in_invoice = 0
            for line in product_seller_line_ids:
                total_in_invoice += line.product_uom_id._compute_quantity(
                    line.quantity, line.product_id.uom_id, round=False
                ) * line._get_demand_contract_share(product_analytic.sale_contract_id)
            for line in product_seller_refund_line_ids:
                total_in_invoice -= line.product_uom_id._compute_quantity(
                    line.quantity, line.product_id.uom_id, round=False
                ) * line._get_demand_contract_share(product_analytic.sale_contract_id)

            for bom in product_analytic.kit_bom_ids:
                for product in bom.product_id or bom.product_tmpl_id.product_variant_ids:
                    seller_line_ids = product_analytic.sale_contract_id.demand_move_line_ids.filtered(
                        lambda line: line.product_id == product and line.move_id.state == 'posted' and line.move_type == 'in_invoice'
                    )
                    seller_refund_line_ids = (
                        product_analytic.sale_contract_id.demand_move_line_ids.filtered(
                            lambda line: line.product_id == product
                            and line.move_id.state == 'posted'
                            and line.move_type == 'in_refund'
                        )
                    )
                    kit_total_in_invoice = 0
                    for line in seller_line_ids:
                        kit_total_in_invoice += line.product_uom_id._compute_quantity(
                            line.quantity, line.product_id.uom_id, round=False
                        ) * line._get_demand_contract_share(product_analytic.sale_contract_id)
                    for line in seller_refund_line_ids:
                        kit_total_in_invoice -= line.product_uom_id._compute_quantity(
                            line.quantity, line.product_id.uom_id, round=False
                        ) * line._get_demand_contract_share(product_analytic.sale_contract_id)
                    need_bom_lines = bom.bom_line_ids.filtered(
                        lambda line: line.product_id == product_analytic.product_id
                    )
                    bom_lines_uom_qty = 0
                    for bom_line in need_bom_lines:
                        bom_lines_uom_qty += (
                            bom_line.product_uom_id._compute_quantity(
                                bom_line.product_qty, bom_line.product_id.uom_id, round=False,
                            ) / bom.product_uom_id._compute_quantity(
                                bom.product_qty, product.uom_id, round=False,
                            )
                        )
                    total_in_invoice += kit_total_in_invoice * bom_lines_uom_qty

            product_analytic.in_invoice = total_in_invoice
            if product_analytic.demand:
                product_analytic.closed = (
                    product_analytic.in_invoice / product_analytic.demand
                )
            else:
                product_analytic.closed = 0

    @api.model_create_multi
    def create(self, vals_list):
        res = super().create(vals_list)
        self.env.ref('sale_demand_vataga.cron_update_product_analytic_moves').with_context({'by_all_time': True})._trigger()
        for product_analytic in res:
            product_analytic.product_id.account_analytic_ids = product_analytic.product_id.product_analytic_ids.mapped('sale_contract_id')
        for kit_bom_id in res.kit_bom_ids:
            products_analytic = self.env['product.analytic'].search([('kit_bom_ids', 'in', kit_bom_id.ids)])
            (kit_bom_id.product_id + kit_bom_id.product_tmpl_id.product_variant_ids).account_analytic_ids = products_analytic.mapped('sale_contract_id')
        res._update_product_fields_translations()
        return res

    def write(self, vals):
        res = super().write(vals)
        for product_analytic in self:
            product_analytic.product_id.account_analytic_ids = (
                product_analytic.product_id.product_analytic_ids.mapped(
                    'sale_contract_id'
                )
            )
        for kit_bom_id in self.kit_bom_ids:
            products_analytic = self.env['product.analytic'].search([('kit_bom_ids', 'in', kit_bom_id.ids)])
            (kit_bom_id.product_id + kit_bom_id.product_tmpl_id.product_variant_ids).account_analytic_ids = products_analytic.mapped('sale_contract_id')
        if 'product_id' in vals:
            self._update_product_fields_translations()
        return res

    def unlink(self):
        product_ids = self.product_id
        kit_bom_ids = self.kit_bom_ids
        res = super().unlink()
        for product in product_ids:
            product.account_analytic_ids = product.product_analytic_ids.mapped('sale_contract_id')
        for kit_bom_id in kit_bom_ids:
            products_analytic = self.env['product.analytic'].search([('kit_bom_ids', 'in', kit_bom_id.ids)])
            (kit_bom_id.product_id + kit_bom_id.product_tmpl_id.product_variant_ids).account_analytic_ids = products_analytic.mapped('sale_contract_id')
        return res

    @api.model
    def _cron_create_product_analytic(self):
        domain = [
            ('sale_contract_id', '!=', False),
            ('product_analytic_id', '=', False),
            ('state', '=', 'sale'),
        ]
        sale_order_line_purchase = self.env['sale.order.line.purchase'].search(
            domain,
            limit=10,
        )
        if sale_order_line_purchase:
            sale_order_line_purchase._sync_product_analytic_id()
            sale_order_line_purchase.flush_recordset(['product_analytic_id'])
            if self.env['sale.order.line.purchase'].search_count(domain):
                self.env.ref(
                    'sale_demand_vataga.cron_create_product_analytic'
                )._trigger()

    @api.model
    def _cron_sync_account_move_ids(self):
        last_id = self.env['ir.config_parameter'].sudo().get_param('sale_demand_vataga.last_product_analytic_id', 0)
        res = self._recompute_account_move_ids(last_id=last_id)
        if res:
            self.env.ref(
                'sale_demand_vataga.cron_update_product_analytic_moves'
            )._trigger()

    @api.model
    def _recompute_account_move_ids(self, domain=None, batch_size=150, last_id=0):
        domain = domain or [('demand', '>', 0), ('in_invoice', '>', 0), ('id', '>', last_id)]
        product_analytics = self.search(
            domain + [('id', '>', last_id)],
            order='id',
            limit=batch_size,
        )
        if not product_analytics:
            self.env['ir.config_parameter'].sudo().set_param('sale_demand_vataga.last_product_analytic_id', 0)
            return False

        product_analytics._compute_account_move_ids()
        next_last_id = product_analytics[-1].id
        self.env['ir.config_parameter'].sudo().set_param(
            'sale_demand_vataga.last_product_analytic_id', next_last_id
        )
        _logger.info(
            f'Update Account Moves for Product Analytic from ID {last_id} to {next_last_id}'
        )
        return True

    def _update_translations(self, other_model, source_field_name, field_name):
        if other_model:
            translations = other_model.get_field_translations(source_field_name)[0]
        else:
            translations = []
            for lang in self.env['res.lang'].get_installed():
                translations.append({'lang': lang[0], 'value': ''})
        for line in self:
            for translation in translations:
                line.update_field_translations(
                    field_name, {translation.get('lang'): translation.get('value', '')}
                )
    def _update_product_fields_translations(self):
        for product_analytic in self:
            product_analytic._update_translations(product_analytic.product_id, 'name', 'product_name')
            product_analytic._update_full_name_translations()

    def _update_full_name_translations(self):
        for line in self:
            product_name_translations = line.get_field_translations('product_name')[0]
            default_code = line.product_id.default_code
            category_name = line.category_name
            manager_name = line.manager_name
            for translation in product_name_translations:
                line.update_field_translations(
                    'name',
                    {
                        translation.get(
                            'lang'
                        ): f'{translation.get("value")} [{default_code}] {translation.get("value")} {category_name} {manager_name}'
                    },
                )
