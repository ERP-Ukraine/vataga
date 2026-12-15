/** @odoo-module **/

import { registry } from '@web/core/registry';
import { FormController } from '@web/views/form/form_controller';
import { formView } from '@web/views/form/form_view';

export class VatagaRequestAccessController extends FormController {
    getStaticActionMenuItems() {
        const items = super.getStaticActionMenuItems();
        const nativeDelete = items.delete;
        if (nativeDelete) {
            items.delete = {
                ...nativeDelete,
                isAvailable: () => nativeDelete.isAvailable() && (
                    this.model.root.data.approval_type !== 'purchase' ||
                    this.model.root.data.vataga_can_delete),
            };
        }
        return items;
    }
}

registry.category('views').add('vataga_purchase_request_access', {
    ...formView, Controller: VatagaRequestAccessController,
});
