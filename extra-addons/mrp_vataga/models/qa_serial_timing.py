"""One staging MO only. Writes on independent cursors, never on the MO cursor."""
from time import perf_counter_ns

from odoo import api, models, sql_db
from odoo.tools import SQL



DB = "odoo17-vataga-staging"
TAG = "QA-SN-23197-TIME-01"


def target(mo):
    return (mo.env.cr.dbname == DB and mo._name == "mrp.production" and mo.ids == [23198]
            and mo.name == "CAB/MO/08514" and mo.origin == TAG)


def log(line, func, message, sample=None):
    try:
        with sql_db.db_connect(DB).cursor() as diag:
            diag.execute("SET LOCAL lock_timeout='200ms'", log_exceptions=False)
            diag.execute("SET LOCAL statement_timeout='800ms'", log_exceptions=False)
            if sample:
                diag.execute("""
                    SELECT state, wait_event_type, wait_event,
                           CASE WHEN wait_event_type='Lock' THEN pg_blocking_pids(pid) END,
                           round(extract(epoch from clock_timestamp()-query_start)::numeric, 2)
                      FROM pg_stat_activity
                     WHERE datname=current_database() AND pid=%s AND usename=current_user
                """, [sample], log_exceptions=False)
                message += " activity=%s" % (diag.fetchone(),)
            diag.execute("""
                INSERT INTO ir_logging(create_date, type, dbname, name, level, message, path, line, func)
                VALUES (clock_timestamp() AT TIME ZONE 'UTC', 'server', %s, %s, 'INFO', %s, %s, %s, %s)
            """, [DB, TAG, message, line[:250], '23198', func[:240]], log_exceptions=False)
    except Exception:
        # Never change the posting outcome if the diagnostic connection fails.
        pass


def nodes(node, level=0):
    detail = ' '.join(str(node[k]) for k in ('Node Type', 'Relation Name', 'Index Name') if k in node)
    yield "%s%s rows=%s cost=%s" % ('.' * level, detail, node.get('Plan Rows'), node.get('Total Cost'))
    for child in node.get('Plans', []):
        yield from nodes(child, level+1)


def diagnose(mo):
    with sql_db.db_connect(DB).cursor() as diag:
        diag.execute('SET TRANSACTION READ ONLY')
        diag.execute("SET LOCAL lock_timeout='200ms'")
        diag.execute("SET LOCAL statement_timeout='3000ms'")
        env = api.Environment(diag, mo.env.uid, dict(mo.env.context))
        sml = env['stock.move.line']
        base = [('lot_id', '=', mo.lot_producing_id.id), ('quantity', '=', 1), ('state', '=', 'done')]
        domain = base + [('location_id.usage', '=', 'production'), ('move_id.unbuild_id', '=', False)]
        diag.execute("""
            SELECT i.relname, x.indisvalid, t.reltuples::bigint
            FROM pg_index x JOIN pg_class i ON x.indexrelid=i.oid
            JOIN pg_class t ON t.oid=x.indrelid
            JOIN pg_attribute a ON a.attrelid=x.indrelid AND a.attnum=x.indkey[0]
            WHERE x.indrelid='stock_move_line'::regclass AND a.attname='lot_id'
        """)
        indexes = diag.fetchall()
        diag.execute("SELECT relname, reltuples::bigint, relpages FROM pg_class WHERE oid IN ('stock_move_line'::regclass, 'stock_move'::regclass)")
        log("plan", "lot_key %s tables %s" % (indexes, diag.fetchall()), 'index and table estimates only')
        diag.execute("SELECT current_setting('work_mem'), current_setting('jit', true), current_setting('server_version_num')")
        log("plan", "work_mem=%s jit=%s pg=%s" % diag.fetchone(), 'settings read only')
        for label, dom in [('original', domain), ('narrow', base)]:
            stmt = sml._search(dom).select('COUNT(*)')
            diag.execute(SQL("EXPLAIN (FORMAT JSON) %s", stmt))
            plan = diag.fetchone()[0][0]['Plan']
            for idx, line in enumerate(nodes(plan)):
                log("plan " + label, "%02d %s" % (idx, line), line)
        start = perf_counter_ns()
        ids = sml.search(base, order='id', limit=81).ids
        log("plan", "narrow %s lines %.3fms" % (len(ids), (perf_counter_ns()-start)/1e6), 'QA lot only')
        if 0 < len(ids) < 80:
            move_ids = sml.browse(ids).move_id.ids
            constrained = [('id', 'in', ids)] + domain[:-1] + [
                ('move_id', 'any', [('id', 'in', move_ids), ('unbuild_id', '=', False)])]
            start = perf_counter_ns()
            count = sml.search_count(constrained)
            log('plan', 'constrained %s match %.3fms' % (count, (perf_counter_ns()-start)/1e6), 'QA lot only')
            stmt = sml._search([('id', 'in', ids)] + domain).select('COUNT(*)')
            diag.execute(SQL("EXPLAIN (FORMAT JSON) %s", stmt))
            for idx, line in enumerate(nodes(diag.fetchone()[0][0]['Plan'])):
                log("plan bounded", "%02d %s" % (idx, line), line)
            start = perf_counter_ns()
            diag.execute(stmt)
            log("plan", "bounded %s match %.3fms" % (diag.fetchone()[0], (perf_counter_ns()-start)/1e6), 'QA lot only')


class Probe(models.Model):
    _inherit = 'mrp.production'

    def web_read(self, specification):
        result = super().web_read(specification)
        if (target(self) and self.state == 'done' and self.lot_producing_id and self.env.user.has_group('base.group_system')
                and self.lot_producing_id.name == '0000075'):
            try:
                diagnose(self)
            except Exception as exc:
                log('plan', type(exc).__name__, 'read-only plan')
        return result
