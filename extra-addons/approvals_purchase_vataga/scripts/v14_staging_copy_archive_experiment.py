# Own TEST records only. All business changes roll back via final UserError.
if env.cr.dbname != 'odoo17-vataga-staging' or env.su:
    raise UserError('Staging only, normal current user.')
source = env['approval.request'].browse(2258).exists()
mixed = env['approval.request'].browse(2261).exists()
if (not source or source.create_uid.id != env.uid or source.name != 'TESTV1400002'
        or not mixed or mixed.create_uid.id != env.uid or mixed.name != 'TESTV1400005'):
    raise UserError('Own TEST fixture guard failed.')
report = {'database': env.cr.dbname, 'archive': [], 'guards': {}}
try:
    for status in ['new', 'pending', 'approved', 'refused', 'cancel']:
        request = source.copy()
        if status != 'new':
            request.action_confirm()
        if status == 'approved':
            request.action_approve()
        elif status == 'refused':
            request.action_refuse()
        elif status == 'cancel':
            request.action_cancel()
        before = request.product_line_ids.ids
        request.action_archive()
        request.product_line_ids.write({'vataga_comment': 'TEST archived status ' + status})
        report['archive'].append({
            'expected_status': status, 'actual_status': request.request_status,
            'archived': not request.active, 'line_ids_preserved': request.product_line_ids.ids == before,
            'comment_saved': request.product_line_ids.vataga_comment == 'TEST archived status ' + status,
        })
        request.action_unarchive()
        report['archive'][-1]['unarchived'] = request.active
    compatible = mixed.copy()
    report['compatible_copy'] = {
        'initiator_preserved': compatible.x_studio_iniciation == mixed.x_studio_iniciation,
        'recipient_preserved': compatible.x_studio_who_recived == mixed.x_studio_who_recived,
        'project_preserved': compatible.vataga_project_account_id == mixed.vataga_project_account_id,
    }
    recipient = mixed.x_studio_who_recived
    if (recipient.create_uid.id != env.uid or recipient.user_id
            or recipient.name != 'TEST V14 20261218 fixture employee recipient'):
        raise UserError('Own TEST employee guard failed; do not archive a linked user.')
    recipient.write({'active': False})
    cleared = mixed.copy()
    report['incompatible_copy'] = {
        'initiator_preserved': cleared.x_studio_iniciation == mixed.x_studio_iniciation,
        'recipient_cleared': not cleared.x_studio_who_recived,
        'source_recipient_preserved': mixed.x_studio_who_recived == recipient,
        'project_preserved': cleared.vataga_project_account_id == mixed.vataga_project_account_id,
    }
    for label, values in [('employee', {'x_studio_who_recived': False}),
                          ('project', {'vataga_project_account_id': False})]:
        try:
            mixed.write(values)
            report['guards'][label] = 'UNEXPECTED ALLOW'
        except Exception as error:
            if not isinstance(error, UserError):
                raise
            report['guards'][label] = str(error)
    # Approvals Admin line deletion remains allowed without purchase history;
    # the product catalog must not be affected.
    recipient.write({'active': True})
    deletable = mixed.copy()
    deletable.action_confirm()
    deletable.action_approve()
    products = deletable.product_line_ids.product_id
    deletable.product_line_ids.unlink()
    report['delete_approved_lines_without_rfq'] = {
        'remaining_lines': len(deletable.product_line_ids),
        'catalog_preserved': products.exists() == products,
    }
    deletable.action_draft()
    deletable.unlink()
    report['delete_returned_draft'] = not deletable.exists()
    cancelled = source.copy()
    cancelled.action_confirm()
    cancelled.action_cancel()
    cancelled.unlink()
    report['delete_cancelled'] = not cancelled.exists()
except Exception as error:
    report['blocked_error'] = str(error)
raise UserError('TEST changes rolled back: ' + str(report))
