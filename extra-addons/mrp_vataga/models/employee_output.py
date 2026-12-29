"""Absolute employee totals: correcting a value must never add it again."""
import math


def replace_employee_output(current, employee_id, quantity, previous, digits=4):
    values = dict(current or {})
    if isinstance(quantity, bool) or not isinstance(quantity, (int, float)) or not math.isfinite(quantity) or quantity < 0:
        raise ValueError('quantity')
    if isinstance(previous, bool) or not isinstance(previous, (int, float)) or not math.isfinite(previous):
        raise ValueError('previous')
    key = str(employee_id)
    quantity = round(quantity, digits)
    old = values.get(key, 0.0)
    # A repeated confirmation is idempotent, including a retried RPC.
    if round(old - previous, digits) and round(old - quantity, digits):
        raise ValueError('stale')
    values[key] = quantity
    return values
