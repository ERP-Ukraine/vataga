from contextvars import ContextVar


# Process-local, cursor-scoped bookkeeping for explicit dates on lines created
# by a header write. It is never a client-supplied context flag or database row.
EXPLICIT_LINE_DATES = ContextVar('purchase_vataga_explicit_line_dates', default=None)
