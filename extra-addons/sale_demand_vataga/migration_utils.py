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
        if created:
            cr.execute(f'CREATE TABLE {relation} '
                       '(line_id INTEGER NOT NULL, contract_id INTEGER NOT NULL, '
                       'PRIMARY KEY (line_id, contract_id))')
    # Use Odoo's default reverse-index name to avoid a duplicate on warm upgrades.
    cr.execute(f'CREATE INDEX IF NOT EXISTS {relation}_contract_id_line_id_idx '
               f'ON {relation} (contract_id, line_id)')

    last_id = scanned = pairs = batches = inserted = deleted = 0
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
            ), expected AS MATERIALIZED (
                SELECT DISTINCT t.line_id, a.id AS contract_id
                FROM targets t JOIN account_analytic_account a ON a.id = t.account_id
            ), removed AS (
                DELETE FROM {relation} r
                WHERE r.line_id > %s AND r.line_id <= %s AND NOT EXISTS (
                    SELECT 1 FROM expected e
                    WHERE e.line_id = r.line_id AND e.contract_id = r.contract_id
                ) RETURNING 1
            ), added AS (
                INSERT INTO {relation} (line_id, contract_id)
                SELECT line_id, contract_id FROM expected ON CONFLICT DO NOTHING
                RETURNING 1
            )
            SELECT (SELECT count(*) FROM expected),
                   (SELECT count(*) FROM added), (SELECT count(*) FROM removed)
        """, (last_id, ids[-1], last_id, ids[-1]))
        expected_count, inserted_count, deleted_count = cr.fetchone()
        pairs += expected_count
        inserted += inserted_count
        deleted += deleted_count
        scanned += len(ids)
        last_id = ids[-1]
        batches += 1
    if created and not diagnostic:
        # Validate FKs once after filling, instead of a trigger lookup per pair.
        # On existing tables the original FK constraints remain in place.
        cr.execute(f'ALTER TABLE {relation} ADD FOREIGN KEY (line_id) '
                   f'REFERENCES {source}(id) ON DELETE CASCADE, '
                   'ADD FOREIGN KEY (contract_id) REFERENCES account_analytic_account(id) ON DELETE CASCADE')
    cr.execute(f'ANALYZE {relation}')
    result = {'relation': relation, 'created': created, 'skipped_existing': False,
              'scanned': scanned, 'pairs': pairs, 'batches': batches,
              'inserted': inserted, 'deleted': deleted,
              'foreign_key_validation_included': not diagnostic,
              'elapsed_ms': round((time.perf_counter() - started) * 1000, 3)}
    _logger.info('Demand allocation relation initialisation: %s', result)
    return result
