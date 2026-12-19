"""Aggregate native indicators; quantities have already been compared in UoM."""


def receipt_summary(lines):
    """Each item is (order state, received-vs-zero, received-vs-ordered)."""
    if not lines:
        return False
    live = [item for item in lines if item[0] != 'cancel']
    if not live:
        return 'cancel'
    if all(item[2] >= 0 for item in live):
        return 'full'
    if any(item[1] > 0 for item in live):
        return 'partial'
    # Net native received quantity accounts for supplier returns. A complete
    # return therefore restores "not received", rather than claiming delivery.
    return 'pending'


def payment_summary(states, has_orders=False, all_cancelled=False):
    """No currency amounts are added across invoices, companies or currencies."""
    states = set(states)
    if not has_orders:
        return False
    if not states:
        return 'cancel' if all_cancelled else 'not_invoiced'
    if len(states) == 1:
        return next(iter(states))
    if states - {'paid', 'reversed', 'partial', 'in_payment', 'not_paid', 'not_invoiced'}:
        # An ERP extension may define states whose mixed meaning is unknown.
        # Preserve a single native state, never fabricate a mixed result.
        return False
    if states <= {'paid', 'reversed'}:
        return 'paid'
    if 'partial' in states or 'paid' in states or 'in_payment' in states:
        return 'partial'
    return 'not_paid'
