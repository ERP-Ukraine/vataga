/** @odoo-module **/

import { registry } from '@web/core/registry';
import { FormController } from '@web/views/form/form_controller';
import { formView } from '@web/views/form/form_view';
import { ListController } from '@web/views/list/list_controller';
import { listView } from '@web/views/list/list_view';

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
        for (const name of ['archive', 'unarchive']) {
            const native = items[name];
            if (native) {
                items[name] = {
                    ...native,
                    isAvailable: () => native.isAvailable() && (
                        this.model.root.data.approval_type === 'purchase' &&
                        this.model.root.data.vataga_can_archive),
                };
            }
        }
        const nativeDuplicate = items.duplicate;
        if (nativeDuplicate) {
            items.duplicate = {
                ...nativeDuplicate,
                isAvailable: () => this.model.root.data.approval_type === 'purchase'
                    ? !this.model.root.isNew && this.model.root.data.vataga_can_duplicate
                    : nativeDuplicate.isAvailable(),
            };
        }
        return items;
    }
}

registry.category('views').add('vataga_purchase_request_access', {
    ...formView, Controller: VatagaRequestAccessController,
});

export class VatagaRequestListController extends ListController {
    getStaticActionMenuItems() {
        const items = super.getStaticActionMenuItems();
        for (const name of ['archive', 'unarchive']) {
            const native = items[name];
            if (native) {
                items[name] = {
                    ...native,
                    isAvailable: () => native.isAvailable() && this.model.root.selection.length > 0 &&
                        this.model.root.selection.every((record) =>
                            record.data.approval_type === 'purchase' && record.data.vataga_can_archive),
                };
            }
        }
        return items;
    }
}

registry.category('views').add('vataga_purchase_request_list_access', {
    ...listView, Controller: VatagaRequestListController,
});
