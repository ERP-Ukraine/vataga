/** @odoo-module **/

import { Component } from '@odoo/owl';
import { registry } from '@web/core/registry';
import { useService } from '@web/core/utils/hooks';
import { standardFieldProps } from '@web/views/fields/standard_field_props';
import { Many2OneField, many2OneField } from '@web/views/fields/many2one/many2one_field';

// These two explicit metadata inputs work inside the otherwise read-only
// x2many. Never change the list's readonly mode or the approved term widgets.
export class LineCommentField extends Component {
    static template = 'approvals_purchase_vataga.LineComment';
    static props = { ...standardFieldProps };

    setup() {
        this.orm = useService('orm');
    }

    async persist(value) {
        const { record, name } = this.props;
        const root = record.model.root;
        if (!record.resId || (!root.data.vataga_lines_locked && !root.data.vataga_purchase_terms_readonly)) {
            // Ordinary draft editing retains native Save/Discard behavior.
            return record.update({ [name]: value });
        }
        // Save existing draft edits before a standalone metadata write; never
        // reload a dirty parent and silently discard the user's entered data.
        if (await root.isDirty() && !await root.save()) {
            return;
        }
        await this.orm.write(record.resModel, [record.resId], { [name]: value }, {
            context: record.context,
        });
        await record.model.load();
    }

    async onChange(event) {
        return this.persist(event.target.value || false);
    }
}

export class LineSupplierField extends Many2OneField {
    static template = 'approvals_purchase_vataga.LineSupplier';

    async updateRecord(value) {
        const { record, name } = this.props;
        if (!record.resId) {
            return record.update({ [name]: value });
        }
        const root = record.model.root;
        if (await root.isDirty() && !await root.save()) {
            return;
        }
        await this.orm.write(record.resModel, [record.resId], { [name]: value ? value[0] : false }, {
            context: record.context,
        });
        await record.model.load();
    }
}

export class LineRfqIssueField extends Component {
    static template = 'approvals_purchase_vataga.LineRfqIssue';
    static props = { ...standardFieldProps };
}

registry.category('fields').add('vataga_line_comment', {
    component: LineCommentField, supportedTypes: ['text'],
    fieldDependencies: [{ name: 'vataga_can_comment', type: 'boolean' }],
});
registry.category('fields').add('vataga_line_supplier', {
    ...many2OneField, component: LineSupplierField,
    fieldDependencies: [{ name: 'vataga_can_choose_supplier', type: 'boolean' }],
    extractProps: (args, dynamicInfo) => ({ ...many2OneField.extractProps(args, dynamicInfo),
        canOpen: false, canCreate: false, canWrite: false,
        canQuickCreate: false, canCreateEdit: false }),
});
registry.category('fields').add('vataga_rfq_issue', {
    component: LineRfqIssueField, supportedTypes: ['char'],
});
