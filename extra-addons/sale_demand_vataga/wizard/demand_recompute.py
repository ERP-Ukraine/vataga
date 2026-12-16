import hashlib
import json
import threading
import time

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

from ..migration_utils import prepare_relation, RELATIONS


class DemandRecomputeWizard(models.TransientModel):
    _name = 'demand.recompute.wizard'
    _description = 'Controlled recalculation of existing demand report rows'

    before_date = fields.Date(string='Створено раніше', required=True, default=fields.Date.today)
    first_id = fields.Integer(string='ID від', default=1, required=True)
    last_id = fields.Integer(string='ID до (0 — без обмеження)', default=0)
    row_limit = fields.Integer(string='Максимум рядків', default=25, required=True)
    with_supply = fields.Boolean(string='Лише рядки із забезпеченням', default=True)
    result = fields.Text(string='Результат перевірки', readonly=True)
    preview_signature = fields.Char(readonly=True)

    def _check_operator(self):
        self.ensure_one()
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Only administrators can recalculate demand reports.'))
        if not 1 <= self.row_limit <= 500 or self.first_id < 1 or self.last_id < 0:
            raise UserError(_('Use a limit from 1 to 500 and a valid ID range.'))
        if self.last_id and self.last_id < self.first_id:
            raise UserError(_('The final ID must be at least the first ID.'))

    def _selected_rows(self):
        domain = [('create_date', '<', fields.Date.to_string(self.before_date)),
                  ('id', '>=', self.first_id)]
        if self.last_id:
            domain.append(('id', '<=', self.last_id))
        if self.with_supply:
            supply_domain = [('in_invoice', '!=', 0)]
            if 'qty_received' in self.env['product.analytic']._fields:
                supply_domain = ['|', ('in_invoice', '!=', 0), ('qty_received', '!=', 0)]
            domain += supply_domain
        return self.env['product.analytic'].with_context(active_test=False).search(
            domain, order='id', limit=self.row_limit,
        )

    def _fingerprint(self, table, where='TRUE', params=()):
        # Table/WHERE are constants below; values are always SQL parameters.
        self.env.cr.execute(
            'SELECT count(*), md5(COALESCE(string_agg(md5(row_to_json(t)::text), '
            "'' ORDER BY t.id), '')) FROM (SELECT * FROM " + table + ' WHERE ' + where + ') t',
            params,
        )
        count, digest = self.env.cr.fetchone()
        return {'count': count, 'md5': digest}

    def _source_scope(self, rows):
        products = rows.product_id
        for row in rows:
            if hasattr(row, '_get_direct_rollup_products'):
                products |= row._get_direct_rollup_products()
                for kit in row._get_kit_products_for_rollup():
                    products |= kit._get_analog_rollup_products()
            else:
                products |= row.kit_bom_ids.product_id | row.kit_bom_ids.product_tmpl_id.product_variant_ids
        # Include all contracts/states and all lines of the source documents.
        pol = self.env['purchase.order.line'].search([('product_id', 'in', products.ids)])
        aml = self.env['account.move.line'].search([('product_id', 'in', products.ids)])
        sol = self.env['sale.order.line'].search([('product_id', 'in', products.ids)])
        return {'products': products.ids, 'purchases': pol.order_id.ids,
                'invoices': aml.move_id.ids, 'sales': sol.order_id.ids}

    def _snapshot(self, rows, scope):
        # The global report identity/demand checksum catches creations, deletions,
        # changed products/contracts and demand changes outside the selected batch.
        self.env.flush_all()
        cr = self.env.cr
        cr.execute("""
            SELECT count(*), md5(COALESCE(string_agg(
                concat_ws(':', id, product_id, sale_contract_id, demand), ',' ORDER BY id), ''))
            FROM product_analytic
        """)
        count, digest = cr.fetchone()
        sources = {}
        for table, where, ids in [
            ('purchase_order', 'id = ANY(%s)', scope['purchases']),
            ('purchase_order_line', 'order_id = ANY(%s)', scope['purchases']),
            ('account_move', 'id = ANY(%s)', scope['invoices']),
            ('account_move_line', 'move_id = ANY(%s)', scope['invoices']),
            ('sale_order', 'id = ANY(%s)', scope['sales']),
            ('sale_order_line', 'order_id = ANY(%s)', scope['sales']),
            ('stock_move', 'purchase_line_id IN (SELECT id FROM purchase_order_line WHERE order_id = ANY(%s))', scope['purchases']),
            ('stock_move_line', 'move_id IN (SELECT id FROM stock_move WHERE purchase_line_id IN '
             '(SELECT id FROM purchase_order_line WHERE order_id = ANY(%s)))', scope['purchases']),
            ('stock_picking', 'id IN (SELECT picking_id FROM stock_move WHERE purchase_line_id IN '
             '(SELECT id FROM purchase_order_line WHERE order_id = ANY(%s)))', scope['purchases']),
            ('sale_order_line_purchase', 'product_analytic_id = ANY(%s)', rows.ids),
        ]:
            sources[table] = self._fingerprint(table, where, (ids,))
        return {
            'report_identity_and_demand': {'count': count, 'md5': digest},
            'selected_report': self._fingerprint('product_analytic', 'id = ANY(%s)', (rows.ids,)),
            'sources': sources,
        }

    def _signature(self, ids, snapshot):
        return hashlib.sha256(json.dumps([ids, snapshot], sort_keys=True).encode()).hexdigest()

    def _run(self, apply):
        total_start = time.perf_counter()
        self._check_operator()
        rows = self._selected_rows()
        if not rows:
            raise UserError(_('No existing report rows match these settings.'))
        ids = rows.ids
        scope = self._source_scope(rows)
        before = self._snapshot(rows, scope)
        signature = self._signature(ids, before)
        if apply and signature != self.preview_signature:
            raise UserError(_('Run a new preview first: the selection or source data changed.'))
        metrics = {'sql_queries': 0, 'sql_ms': 0.0, 'sql_max_ms': 0.0}
        thread = threading.current_thread()
        hooks = getattr(thread, 'query_hooks', None)
        owns_hooks = hooks is None
        if owns_hooks:
            hooks = []
            thread.query_hooks = hooks

        def query_hook(cr, query, params, start, context):
            def finished(duration):
                metrics['sql_queries'] += 1
                metrics['sql_ms'] += duration * 1000
                metrics['sql_max_ms'] = max(metrics['sql_max_ms'], duration * 1000)
            return finished

        hooks.append(query_hook)
        wall_start, cpu_start = time.perf_counter(), time.process_time()
        try:
            # One request, one transaction. Any failed invariant rolls back the
            # applied calculation too. The private method never commits.
            with self.env.cr.savepoint():
                computed = self.env['product.analytic']._recompute_demand_allocations(
                    [('id', 'in', ids)], batch_size=25, dry_run=not apply,
                )
                after = self._snapshot(rows, scope)
                identity_ok = before['report_identity_and_demand'] == after['report_identity_and_demand']
                sources_ok = before['sources'] == after['sources']
                dry_run_ok = apply or before['selected_report'] == after['selected_report']
                if not (identity_ok and sources_ok and dry_run_ok):
                    raise UserError(_('Integrity check failed. All recalculation changes were rolled back.'))
        finally:
            metrics['elapsed_ms'] = (time.perf_counter() - wall_start) * 1000
            metrics['process_cpu_ms'] = (time.process_time() - cpu_start) * 1000
            hooks.remove(query_hook)
            if owns_hooks:
                del thread.query_hooks
        metrics = {key: round(value, 3) if isinstance(value, float) else value
                   for key, value in metrics.items()}
        metrics['total_elapsed_ms'] = round((time.perf_counter() - total_start) * 1000, 3)
        metrics['measurement_scope'] = 'SQL/CPU: recalculation and after-audit; total_elapsed_ms: selection and both audits included'
        result = {
            'mode': 'APPLIED' if apply else 'DRY_RUN_ROLLED_BACK',
            **computed, 'row_ids': ids, 'next_first_id': max(ids) + 1,
            'before_date': fields.Date.to_string(self.before_date),
            'integrity': {'report_count_ids_products_contracts_demand_unchanged': identity_ok,
                          'source_documents_all_columns_unchanged': sources_ok,
                          'dry_run_report_unchanged': dry_run_ok if not apply else None},
            'before': before, 'after': after, 'metrics': metrics,
        }
        # An applied result cannot serve as approval for another selection.
        self.write({'result': json.dumps(result, ensure_ascii=False, indent=2),
                    'preview_signature': False if apply else signature})
        return {'type': 'ir.actions.act_window', 'res_model': self._name,
                'res_id': self.id, 'view_mode': 'form', 'target': 'new'}

    def action_preview(self):
        return self._run(apply=False)

    def action_apply(self):
        return self._run(apply=True)

    def action_upgrade_probe(self):
        """Exercise a cold relation backfill on staging-sized real source data.

        New TEMP tables disappear at the end of this request. Existing M2Ms,
        source documents and report metrics are never written by this probe.
        """
        self._check_operator()
        rows = self._selected_rows()
        if not rows:
            raise UserError(_('No existing report rows match these settings.'))
        total_start = time.perf_counter()
        scope = self._source_scope(rows)
        before = self._snapshot(rows, scope)
        result = {'mode': 'COLD_UPGRADE_TEMP_TABLES_ONLY', 'relations': {}}
        with self.env.cr.savepoint():
            for kind, (relation, source, parent, parent_field) in RELATIONS.items():
                model_name = source.replace('_', '.')
                if 'demand_contract_ids' not in self.env[model_name]._fields:
                    result['relations'][kind] = {'skipped': 'demand extension not installed'}
                    continue
                # purchase_order_line/account_move_line correspond exactly to
                # these Odoo model names; no user-supplied model/table is used.
                data = prepare_relation(self.env.cr, kind, diagnostic=True)
                probe = data['relation']
                self.env.cr.execute(f"""
                    SELECT count(*) FROM (
                        (SELECT line_id, contract_id FROM {probe}
                         EXCEPT SELECT line_id, contract_id FROM {relation})
                        UNION ALL
                        (SELECT line_id, contract_id FROM {relation}
                         EXCEPT SELECT line_id, contract_id FROM {probe})
                    ) differences
                """)
                data['pairs_different_from_current_stored_field'] = self.env.cr.fetchone()[0]
                self.env.cr.execute(f"""
                    (SELECT DISTINCT line_id FROM {probe} ORDER BY line_id LIMIT 100)
                    UNION (SELECT DISTINCT line_id FROM {probe} ORDER BY line_id DESC LIMIT 100)
                """)
                sample_ids = [item[0] for item in self.env.cr.fetchall()]
                self.env.cr.execute(f'SELECT line_id, contract_id FROM {probe} WHERE line_id = ANY(%s)', (sample_ids,))
                sql_pairs = set(self.env.cr.fetchall())
                expected_pairs = set()
                lines = self.env[model_name].browse(sample_ids)
                shares_by_line = {line.id: line._get_demand_contract_shares() for line in lines}
                account_ids = {identifier for shares in shares_by_line.values()
                               for identifier, share in shares.items() if share}
                valid_ids = set(self.env['account.analytic.account'].browse(account_ids).exists().ids)
                for line_id, shares in shares_by_line.items():
                    expected_pairs.update((line_id, identifier) for identifier, share in shares.items()
                                          if share and identifier in valid_ids)
                data['sample_rows_compared_to_python'] = len(sample_ids)
                data['sample_pairs_equal_python'] = sql_pairs == expected_pairs
                if sql_pairs != expected_pairs:
                    raise UserError(_('Cold-upgrade SQL differs from the allocation calculation.'))
                result['relations'][kind] = data
            after = self._snapshot(rows, scope)
            if before != after:
                raise UserError(_('The probe detected changes to report/source data. No probe changes were saved.'))
        self.env.cr.execute("""SELECT name, latest_version, state FROM ir_module_module
            WHERE name IN ('sale_demand_vataga', 'purchase_demand_vataga',
                           'product_alternatives_vataga', 'account_vataga') ORDER BY name""")
        result['database_module_versions'] = self.env.cr.dictfetchall()
        result['report_and_sources_unchanged'] = before == after
        result['report_identity_and_demand'] = before['report_identity_and_demand']
        result['total_elapsed_ms'] = round((time.perf_counter() - total_start) * 1000, 3)
        self.write({'result': json.dumps(result, ensure_ascii=False, indent=2),
                    'preview_signature': False})
        return {'type': 'ir.actions.act_window', 'res_model': self._name,
                'res_id': self.id, 'view_mode': 'form', 'target': 'new'}
