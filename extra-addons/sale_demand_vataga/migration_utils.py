"""Cold-upgrade support without an ORM-wide computed-field backfill.

Only the two relation tables are written. No source document, report metric,
ORM Environment, explicit commit or background job is involved.
"""
import logging
import time


_logger = logging.getLogger(__name__)

RELATIONS = {
    'invoice': ('demand_invoice_contract_rel', 'account_move_line', 'account_move', 'move_id'),
    'purchase': ('demand_purchase_contract_rel', 'purchase_order_line', 'purchase_order', 'order_id'),
}


def prepare_relation(cr, kind, batch_size=10000, diagnostic=False):
    if kind not in RELATIONS or not 1 <= batch_size <= 10000:
        raise ValueError('Invalid relation or batch size')
    relation, source, parent, parent_field = RELATIONS[kind]
    started = time.perf_counter()
    if diagnostic:
        relation = 'demand_upgrade_probe_' + kind
        cr.execute(f'CREATE TEMP TABLE {relation} '
                   '(line_id INTEGER NOT NULL, contract_id INTEGER NOT NULL, '
                   'PRIMARY KEY (line_id, contract_id)) ON COMMIT DROP')
        created = True
    else:
        cr.execute('SELECT to_regclass(%s)', (relation,))
        created = cr.fetchone()[0] is None
        if not created:
            # A previous successful install/upgrade already populated the field.
            # Do not silently rebuild existing relations or touch report values.
            return {'relation': relation, 'created': False, 'skipped_existing': True,
                    'elapsed_ms': round((time.perf_counter() - started) * 1000, 3)}
        cr.execute(f'CREATE TABLE {relation} '
                   '(line_id INTEGER NOT NULL, contract_id INTEGER NOT NULL, '
                   'PRIMARY KEY (line_id, contract_id))')
    cr.execute(f'CREATE INDEX {relation}_contract_line_idx ON {relation} (contract_id, line_id)')
    if not diagnostic:
        # Match Odoo's M2M schema, including cascades. The ORM still reflects the
        # relation and checks its foreign keys after model initialisation.
        cr.execute(f'ALTER TABLE {relation} ADD FOREIGN KEY (line_id) '
                   f'REFERENCES {source}(id) ON DELETE CASCADE, '
                   'ADD FOREIGN KEY (contract_id) REFERENCES account_analytic_account(id) ON DELETE CASCADE')

    last_id = scanned = pairs = batches = 0
    while True:
        cr.execute(f'SELECT id FROM {source} WHERE id > %s ORDER BY id LIMIT %s',
                   (last_id, batch_size))
        ids = [item[0] for item in cr.fetchall()]
        if not ids:
            break
        # The SQL token grammar is the decimal integer account IDs produced by
        # Odoo. No percentage normalization or header fallback for nonempty JSON.
        # Deduplicate IDs within a composite key before summing different keys.
        cr.execute(f"""
            WITH lines AS MATERIALIZED (
                SELECT l.id, l.analytic_distribution, l.seller_contract_id,
                       p.seller_contract_id AS header_contract_id
                FROM {source} l JOIN {parent} p ON p.id = l.{parent_field}
                WHERE l.id > %s AND l.id <= %s
            ), weights AS (
                SELECT l.id AS line_id,
                       CASE WHEN token ~ '^[0-9]{{1,10}}$' THEN
                           CASE WHEN token::bigint <= 2147483647 THEN token::integer END
                       END AS account_id,
                       entry.value::double precision / 100.0 AS share
                FROM lines l
                CROSS JOIN LATERAL jsonb_each_text(
                    CASE WHEN jsonb_typeof(l.analytic_distribution) = 'object'
                         THEN l.analytic_distribution ELSE '{{}}'::jsonb END
                ) entry
                CROSS JOIN LATERAL (
                    SELECT DISTINCT btrim(value) AS token
                    FROM unnest(string_to_array(entry.key, ',')) AS parts(value)
                ) tokens
            ), targets AS (
                SELECT line_id, account_id FROM weights
                GROUP BY line_id, account_id HAVING sum(share) <> 0
                UNION ALL
                SELECT id, COALESCE(seller_contract_id, header_contract_id)
                FROM lines
                WHERE analytic_distribution IS NULL OR analytic_distribution = '{{}}'::jsonb
                      OR analytic_distribution IN ('false'::jsonb, 'null'::jsonb)
            )
            INSERT INTO {relation} (line_id, contract_id)
            SELECT DISTINCT t.line_id, a.id
            FROM targets t JOIN account_analytic_account a ON a.id = t.account_id
            ON CONFLICT DO NOTHING
        """, (last_id, ids[-1]))
        pairs += cr.rowcount
        scanned += len(ids)
        last_id = ids[-1]
        batches += 1
    cr.execute(f'ANALYZE {relation}')
    result = {'relation': relation, 'created': created, 'skipped_existing': False,
              'scanned': scanned, 'pairs': pairs, 'batches': batches,
              'elapsed_ms': round((time.perf_counter() - started) * 1000, 3)}
    _logger.info('Demand allocation relation initialisation: %s', result)
    return result
