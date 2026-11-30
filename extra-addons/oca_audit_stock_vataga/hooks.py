def post_init_hook(env):
    """Create only the requested pilot rules; never alter existing rules."""
    for model_name in ('product.template', 'mrp.bom', 'stock.move'):
        model_id = env['ir.model']._get_id(model_name)
        if not env['auditlog.rule'].search_count([('model_id', '=', model_id)]):
            excluded = env['ir.model.fields'].search([
                ('model_id', '=', model_id),
                '|', ('ttype', 'in', ['binary', 'html', 'text']),
                ('name', 'in', ['message_ids', 'message_follower_ids', 'activity_ids']),
            ])
            rule = env['auditlog.rule'].create({
                'name': 'Vataga pilot: ' + model_name,
                'model_id': model_id, 'log_type': 'full',
                'log_create': True, 'log_write': True, 'log_unlink': True,
                'log_read': False, 'capture_record': True,
                'fields_to_exclude_ids': [(6, 0, excluded.ids)],
            })
            rule.subscribe()
