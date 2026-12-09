from odoo import Command, _, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _vataga_check_copy_source(self, picking_code):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if self.picking_type_code != picking_code:
            if picking_code == 'incoming':
                raise UserError(_(
                    'Оберіть надходження для копіювання як внутрішнє переміщення.'
                ))
            raise UserError(_(
                'Оберіть внутрішнє переміщення для дублювання з фактичною кількістю.'
            ))

    def _vataga_open_copy(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'view_mode': 'form',
            'res_id': self.id,
            'target': 'current',
            # Do not keep receipt menu defaults when opening an internal transfer.
            'context': {
                key: value for key, value in self.env.context.items()
                if not key.startswith('default_')
                and key not in ('active_id', 'active_ids', 'active_model',
                                'restricted_picking_type_code')
            },
        }

    def action_copy_as_internal_transfer(self):
        self._vataga_check_copy_source('incoming')
        context = self._vataga_open_copy()['context']
        Picking = self.env['stock.picking'].with_context(
            context, restricted_picking_type_code='internal',
        )
        # Use Odoo's normal internal-transfer defaults, not the receipt header.
        defaults = Picking.default_get(['picking_type_id'])
        if not defaults.get('picking_type_id'):
            raise UserError(_('Налаштуйте доступний тип внутрішнього переміщення.'))
        picking = Picking.create({'picking_type_id': defaults['picking_type_id']})
        self.env['stock.move'].with_context(context).create([
            {
                'name': move.product_id.display_name,
                'product_id': move.product_id.id,
                'product_uom': move.product_uom.id,
                'product_uom_qty': move.product_uom_qty,
                'picking_id': picking.id,
                'company_id': picking.company_id.id,
                'location_id': picking.location_id.id,
                'location_dest_id': picking.location_dest_id.id,
            }
            for move in self.move_ids
        ])
        return picking._vataga_open_copy()

    def action_duplicate_with_actual_quantity(self):
        self._vataga_check_copy_source('internal')
        # Keep native copy_data hooks and copy=False semantics on every move.
        # quantity already sums all detailed lines in the move's UoM without
        # rounding each individual line (including zero-demand Zebra lines).
        moves = [Command.create(move.copy_data({
            'product_uom_qty': move.quantity,
            'move_line_ids': [],
            # Odoo otherwise autoconfirms copies of additional operations.
            'additional': False,
        })[0]) for move in self.move_ids]
        picking = self.copy({'move_ids': moves, 'move_line_ids': []})
        return picking._vataga_open_copy()

    def _check_internal_move_locations(self):
        for picking in self.filtered(
            lambda picking: picking.picking_type_code == 'internal'
        ):
            relevant_moves = picking.move_ids.filtered(
                lambda move: move.state != 'cancel' and not move.scrapped
            )
            if any(
                move.location_id != picking.location_id
                or move.location_dest_id != picking.location_dest_id
                for move in relevant_moves
            ):
                raise UserError(
                    _(
                        'Неможливо провести внутрішнє переміщення.\n'
                        'Місце джерела або призначення в одному з товарів не '
                        'відповідає місцям переміщення.\n'
                        'Перевірте документ перед проведенням.'
                    )
                )

    def button_validate(self):
        self._check_internal_move_locations()
        return super().button_validate()


# Transfer/package labels are disabled. The product label override remains active
# through views/report_product_label_dymo.xml.
#
# from odoo import _, api, fields, models
# from odoo.exceptions import UserError, ValidationError
#
#
# class StockPicking(models.Model):
#     _inherit = 'stock.picking'
#
#     box_count = fields.Integer(
#         string='Кількість коробок',
#         default=1,
#         required=True,
#         copy=False,
#     )
#
#     @api.constrains('box_count')
#     def _check_box_count(self):
#         for picking in self:
#             if picking.box_count < 1:
#                 raise ValidationError(_('The number of boxes must be at least 1.'))
#
#     def _use_vataga_transfer_labels(self):
#         self.ensure_one()
#         return self.picking_type_code in ('incoming', 'outgoing', 'internal')
#
#     def _get_vataga_transfer_label_locations(self):
#         self.ensure_one()
#
#         source_name = self.location_id.complete_name or ''
#         destination_name = self.location_dest_id.complete_name or ''
#         partner_name = self.partner_id.commercial_partner_id.display_name or ''
#
#         if self.picking_type_code == 'incoming':
#             return partner_name or source_name, destination_name
#         if self.picking_type_code == 'outgoing':
#             return source_name, partner_name or destination_name
#         if self.picking_type_code in ('internal', 'mrp_operation'):
#             return source_name, destination_name
#         return source_name, destination_name
#
#     def _get_vataga_transfer_label_title(self):
#         self.ensure_one()
#         return self.name or ''
#
#     def _get_vataga_transfer_label_lines(self):
#         self.ensure_one()
#         source_name, destination_name = self._get_vataga_transfer_label_locations()
#         partner_name = self.partner_id.commercial_partner_id.display_name or ''
#
#         if self.picking_type_code == 'incoming':
#             return (
#                 f'Постачальник: {partner_name or source_name}',
#                 f'Призначення: {destination_name}',
#             )
#         if self.picking_type_code == 'outgoing':
#             return (
#                 f'Джерело: {source_name}',
#                 f'Клієнт: {partner_name or destination_name}',
#             )
#         return (
#             f'Джерело: {source_name}',
#             f'Призначення: {destination_name}',
#         )
#
#     def action_print_vataga_transfer_labels(self):
#         printable_pickings = self.filtered(lambda picking: picking._use_vataga_transfer_labels())
#         if not printable_pickings:
#             raise UserError(_('Transfer labels are available only for receipts, deliveries and internal transfers.'))
#
#         return self.env.ref(
#             'product_vataga.action_report_stock_picking_transfer_labels_v2'
#         ).report_action(printable_pickings, config=False)
#
#     def action_open_label_layout(self):
#         if not all(picking._use_vataga_transfer_labels() for picking in self):
#             return super().action_open_label_layout()
#         return self.action_print_vataga_transfer_labels()
#
#     def action_open_label_type(self):
#         if not all(picking._use_vataga_transfer_labels() for picking in self):
#             return super().action_open_label_type()
#         return self.action_print_vataga_transfer_labels()
