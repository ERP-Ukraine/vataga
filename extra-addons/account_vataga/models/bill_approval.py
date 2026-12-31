from odoo import _, api, models
from odoo.exceptions import AccessError, UserError


MODERATOR = 'x_studio_boolean_field_507_1ikhk7qd9'
ACCOUNTANT = 'x_studio_boolean_field_8c0_1il153r8h'
FINAL = 'x_studio_taras_ok'
ACCOUNTING_NOTE = 'Погоджено бухгалтерією'
FINAL_NOTE = 'Погоджено (фінально) — автоматично: зелений рейтинг, сума менша за 50 000 грн.'
ACTION_CODE = 'record._vataga_accountant_approve()'


class AccountMove(models.Model):
    _inherit = 'account.move'

    @api.model
    def _configure_bill_approval(self):
        # Studio buttons reference this database action directly. Preserve its
        # identity and groups, including deployment-specific accounting roles.
        action = self.env['ir.actions.server'].with_context(lang='en_US').search([
            ('model_id.model', '=', 'account.move'),
            ('name', '=', 'Moderation_bill_step2'),
        ])
        if not action:
            return
        if len(action) != 1 or action.state != 'code' or not action.groups_id:
            raise UserError(_('Check the accounting approval action and its groups.'))
        if action.code.strip() == ACTION_CODE:
            return
        expected = [
            f'record["{ACCOUNTANT}"] = "true"',
            f'msg = "{ACCOUNTING_NOTE}"',
            'record.message_post(body=msg)',
        ]
        if [line.strip() for line in (action.code or '').splitlines() if line.strip()] != expected:
            raise UserError(_('The accounting approval action has changed. Review its code.'))
        action.write({'code': ACTION_CODE})

    def _vataga_bill_total_uah(self):
        self.ensure_one()
        uah = self.env.ref('base.UAH')
        if self.company_currency_id == uah:
            return abs(self.amount_total_signed)
        return self.currency_id._convert(
            abs(self.amount_total), uah, self.company_id, self.date,
        )

    def _vataga_accountant_approve(self):
        # Private entry point called only by the group-restricted server action.
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        self.env.cr.execute('SELECT id FROM account_move WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset([MODERATOR, ACCOUNTANT, FINAL])
        if self[ACCOUNTANT]:
            return
        if self.move_type == 'in_invoice' and not self[MODERATOR]:
            raise UserError(_('Спочатку рахунок має погодити модератор.'))

        self.write({ACCOUNTANT: True})
        self.message_post(body=ACCOUNTING_NOTE)
        if self.move_type != 'in_invoice' or self[FINAL]:
            return
        rating = self.partner_id.supplier_reliability_rating_id
        if rating != self.env.ref('supplier_reliability_rating.supplier_reliability_rating_approved'):
            return
        if self.env.ref('base.UAH').compare_amounts(self._vataga_bill_total_uah(), 50000) < 0:
            super(AccountMove, self).write({FINAL: True})
            self.message_post(body=FINAL_NOTE)

    def write(self, vals):
        if (vals.get(FINAL) and FINAL in self._fields
                and not self.env.user.has_group('base.group_system')
                and any(move.move_type == 'in_invoice' for move in self)):
            raise AccessError(_('Недостатньо прав для фінального погодження.'))
        return super().write(vals)
