/** @odoo-module **/

import { onWillStart } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { FormController } from "@web/views/form/form_controller";

// Preserve the existing picking_form controller (including Barcode extensions).
// Other models return the original menu without additions or filtering.
patch(FormController.prototype, {
    setup() {
        super.setup(...arguments);
        if (this.props.resModel === "stock.picking") {
            this.vatagaCanCopyPicking = false;
            onWillStart(async () => {
                this.vatagaCanCopyPicking = await this.user.hasGroup("stock.group_stock_user");
            });
        }
    },

    getStaticActionMenuItems() {
        const items = super.getStaticActionMenuItems(...arguments);
        if (this.props.resModel !== "stock.picking") {
            return items;
        }
        const duplicate = items.duplicate;
        const available = (code) =>
            this.vatagaCanCopyPicking &&
            this.archInfo.activeActions.create &&
            Boolean(this.model.root.resId) &&
            this.model.root.data.picking_type_code === code;
        const execute = async (method) => {
            const action = await this.orm.call("stock.picking", method, [[this.model.root.resId]]);
            // /web/action/run normally supplies views for these server actions;
            // direct ORM results need the same form-view descriptor.
            return this.actionService.doAction({
                ...action,
                views: action.views || [[false, "form"]],
            });
        };
        return {
            ...items,
            vatagaCopyAsInternal: {
                sequence: duplicate.sequence + 1,
                icon: duplicate.icon,
                description: _t("Копіювати як внутрішнє переміщення"),
                isAvailable: () => available("incoming"),
                callback: () => execute("action_copy_as_internal_transfer"),
            },
            vatagaDuplicateActual: {
                sequence: duplicate.sequence + 2,
                icon: duplicate.icon,
                description: _t("Дублювати з фактичною кількістю"),
                isAvailable: () => available("internal"),
                callback: () => execute("action_duplicate_with_actual_quantity"),
            },
        };
    },
});
