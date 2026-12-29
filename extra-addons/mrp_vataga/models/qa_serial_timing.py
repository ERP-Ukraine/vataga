"""One staging MO only. Writes on independent cursors, never on the MO cursor."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import os
import sys
from threading import Event, Thread, get_ident
from time import perf_counter_ns
from uuid import uuid4

from odoo import api, models, sql_db


_current = ContextVar("qa_serial_23198", default=None)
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


class Probe(models.Model):
    _inherit = 'mrp.production'

    def web_read(self, specification):
        result = super().web_read(specification)
        if target(self) and self.state == 'draft' and self.env.user.has_group('base.group_system'):
            try:
                with sql_db.db_connect(DB).cursor() as test:
                    run = uuid4().hex[:8]
                    log('probe ' + run, 'independent', 'before test rollback', test._cnx.get_backend_pid())
                    test.rollback()
                    log('probe ' + run, 'survived', 'after test rollback')
            except Exception:
                pass
        return result


class Trace:
    def __init__(self, cr):
        self.cr = cr
        self.started = perf_counter_ns()
        self.run = uuid4().hex[:8]
        self.pid = cr._cnx.get_backend_pid()
        self.thread = get_ident()
        self.seq = 0
        self.active = 'entry'
        self.stop = Event()

    def event(self, stage, event, seq=0, elapsed=None, queries=None, sample=None, stack=''):
        ms = (perf_counter_ns() - self.started) / 1e6
        line = "%s %03d %s +%.1f %sms Q%s" % (self.run, seq, event, ms, elapsed, queries)
        log(line, stage, "worker=%s pgpid=%s %s %s %s" % (os.getpid(), self.pid, line, stage, stack), sample)

    def watch(self):
        # No environment, cursor, arguments or locals from the business transaction.
        for i in range(140):
            if self.stop.wait(2 if i < 6 else 15):
                return
            try:
                frame = sys._current_frames().get(self.thread)
                chain = []
                while frame and len(chain) < 26:
                    code = frame.f_code
                    chain.append('%s:%d:%s' % (os.path.basename(code.co_filename), frame.f_lineno, code.co_name))
                    frame = frame.f_back
                del frame
                if not self.stop.is_set():
                    self.event(self.active, 'sample', self.seq, sample=self.pid, stack=' > '.join(chain))
            except Exception:
                return

    def finish(self, result):
        self.stop.set()
        self.event('transaction', result)


@contextmanager
def phase(cr, label):
    trace = _current.get()
    if trace is None or trace.cr is not cr:
        yield
        return
    trace.seq += 1
    seq = trace.seq
    previous = trace.active
    trace.active = label
    count = cr.sql_log_count
    trace.event(label, "begin", seq)
    start = perf_counter_ns()
    outcome = "end"
    try:
        yield
    except BaseException as exc:
        outcome = type(exc).__name__
        raise
    finally:
        trace.event(label, outcome, seq, round((perf_counter_ns() - start) / 1e6, 3),
                    cr.sql_log_count - count)
        trace.active = previous


def timed(method):
    label = method.__module__.split(".addons.")[-1] + "." + method.__qualname__

    @wraps(method)
    def wrapped(self, *args, **kwargs):
        trace = _current.get()
        if trace is None or self.env.cr is not trace.cr:
            return method(self, *args, **kwargs)
        with phase(trace.cr, label):
            return method(self, *args, **kwargs)
    return wrapped


def entry(method):
    measured = timed(method)

    @wraps(method)
    def wrapped(self, *args, **kwargs):
        cr = self.env.cr
        if _current.get() is not None or not target(self):
            return measured(self, *args, **kwargs)
        try:
            trace = Trace(cr)
            cr.postcommit.add(lambda: trace.finish("postcommit"))
            cr.postrollback.add(lambda: trace.finish("postrollback"))
            Thread(target=trace.watch, name="QA-23198", daemon=True).start()
        except Exception:
            return method(self, *args, **kwargs)
        token = _current.set(trace)
        try:
            return measured(self, *args, **kwargs)
        finally:
            _current.reset(token)
    return wrapped
