from odoo import api, fields, models


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    def action_confirm(self):
        result = super().action_confirm()
        for production in self:
            if production.user_id:
                all_child_productions = production._get_all_children()
                if all_child_productions:
                    all_child_productions.write({'user_id': production.user_id.id})
        return result

    @api.depends('bom_id')
    def _compute_product_qty(self):
        # Selecting the missing BoM on an already-created procurement MO must
        # not replace its explicit demand with the BoM's unit reference amount.
        quantities = {production: production.product_qty or production._origin.product_qty for production in self
            if production.state == 'draft' and production.bom_id and production._origin
            and not production._origin.bom_id and production._origin.move_dest_ids
            and production.product_id == production._origin.product_id
            and production._origin.product_qty > 0}
        super()._compute_product_qty()
        for production, quantity in quantities.items():
            production.product_qty = quantity

    @api.depends('bom_id', 'product_id', 'product_qty', 'product_uom_id')
    def _compute_workorder_ids(self):
        # Odoo 17's compute only reuses persisted WO ids. A second Form onchange
        # appends another pair while the first pair still consists of NewIds.
        # Temporarily remove only unsaved BoM-generated rows, let native decide
        # which operations still apply, then reuse their original draft rows.
        drafts = {}
        for production in self.filtered(lambda row: row.state == 'draft'):
            virtual = production.workorder_ids.filtered(lambda wo: wo.operation_id and not wo._origin)
            if virtual:
                drafts[production] = {wo.operation_id.id: wo for wo in reversed(virtual)}
                production.workorder_ids -= virtual
        super()._compute_workorder_ids()
        for production, original in drafts.items():
            generated = production.workorder_ids.filtered(lambda wo: not wo._origin and wo.operation_id.id in original)
            restored = self.env['mrp.workorder']
            for workorder in generated:
                restored |= original[workorder.operation_id.id]
            production.workorder_ids = (production.workorder_ids - generated) | restored

    def _get_all_children(self):
        self.ensure_one()
        all_children = self.env['mrp.production']

        def _find_all_children_recurse(prods):
            nonlocal all_children
            for prod in prods:
                children = prod._get_children()
                if children:
                    new_children = children - all_children
                    all_children |= new_children
                    _find_all_children_recurse(new_children)

        _find_all_children_recurse(self)
        return all_children.filtered(lambda child: not child.user_id and child.state not in ['cancel', 'done'])
