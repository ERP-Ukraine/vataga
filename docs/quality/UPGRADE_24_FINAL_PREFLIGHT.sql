-- READ ONLY. Run only in an isolated licensed EE rehearsal database.
-- No production database copy is required or authorized by this checklist.
BEGIN READ ONLY;

SELECT name, state, latest_version
FROM ir_module_module
WHERE name IN ('quality_vataga','maintenance','quality_control','quality_mrp',
              'mrp_workorder','barcodes','approvals','repair','purchase_stock',
              'approvals_purchase','approvals_purchase_vataga') ORDER BY name;
SELECT model,name,ttype,state FROM ir_model_fields
WHERE model IN ('approval.category','approval.request') AND name='approval_type'
ORDER BY model;

-- Existing Studio/manual field definitions must be reconciled with the code;
-- do not assume an absent Python declaration means an absent database column.
SELECT model, name, ttype, state, required, relation
FROM ir_model_fields
WHERE (model IN ('quality.point','quality.check') AND name='x_control_stage')
   OR (model='quality.alert' AND name='production_case_key')
ORDER BY model, name;
SELECT COALESCE(to_jsonb(q)->>'x_control_stage','<NULL/absent>') AS stage, count(*)
FROM quality_point q GROUP BY 1 ORDER BY 1;
SELECT quality_state, COALESCE(to_jsonb(q)->>'x_control_stage','<NULL/absent>') AS stage, count(*)
FROM quality_check q GROUP BY 1,2 ORDER BY 1,2;

-- Migration .28 finds CAB production types only when both defaults equal Stock.
SELECT w.id AS warehouse_id,w.company_id,t.id AS type_id,
       t.default_location_src_id,t.default_location_dest_id,w.lot_stock_id,
       COALESCE(to_jsonb(t)->>'quality_quarantine_location_id','<absent>') AS quality_location,
       (t.default_location_src_id=w.lot_stock_id AND
        t.default_location_dest_id=w.lot_stock_id) AS migration_candidate
FROM stock_warehouse w JOIN stock_picking_type t ON t.warehouse_id=w.id
WHERE w.code='CAB' AND t.code='mrp_operation' ORDER BY w.company_id,t.id;
SELECT l.id,l.company_id,l.location_id,l.usage,l.active
FROM stock_location l JOIN stock_warehouse w ON l.location_id=w.view_location_id
WHERE w.code='CAB' AND COALESCE((to_jsonb(l)->>'quality_quarantine')::boolean,false);

-- Existing identities/results must not be merged or repaired automatically.
SELECT quality_check_id,sample_number,count(*)
FROM quality_check_sample GROUP BY 1,2 HAVING count(*)>1;
SELECT count(*) AS non_positive_sample_numbers FROM quality_check_sample WHERE sample_number<=0;
SELECT quality_check_id,sample_id,column_id,count(*)
FROM quality_check_measurement_value GROUP BY 1,2,3 HAVING count(*)>1;

-- Compare before/after: same legacy business counts, states and balances.
SELECT quality_state,count(*) FROM quality_check GROUP BY 1 ORDER BY 1;
SELECT stage_id,decision_type,is_approved,count(*) FROM quality_alert GROUP BY 1,2,3 ORDER BY 1,2,3;
SELECT company_id,state,count(*) FROM stock_move GROUP BY 1,2 ORDER BY 1,2;
SELECT company_id,count(*),sum(quantity) AS quantity,sum(reserved_quantity) AS reserved
FROM stock_quant GROUP BY 1 ORDER BY 1;
SELECT company_id,count(*),sum(quantity) AS quantity,sum(value) AS value
FROM stock_valuation_layer GROUP BY 1 ORDER BY 1;
SELECT 'SML' AS evidence,count(*),md5(string_agg(jsonb_build_array(
    id,move_id,picking_id,product_id,lot_id,location_id,location_dest_id,
    quantity,owner_id,package_id,result_package_id,state)::text,E'\n' ORDER BY id)) AS fingerprint
FROM stock_move_line;
SELECT 'quants' AS evidence,count(*),md5(string_agg(jsonb_build_array(
    id,company_id,product_id,lot_id,location_id,owner_id,package_id,
    quantity,reserved_quantity)::text,E'\n' ORDER BY id)) AS fingerprint
FROM stock_quant;
SELECT 'valuation' AS evidence,count(*),md5(string_agg(jsonb_build_array(
    id,stock_move_id,company_id,product_id,quantity,value,remaining_qty,remaining_value)::text,
    E'\n' ORDER BY id)) AS fingerprint FROM stock_valuation_layer;

-- Capture all existing group memberships before/after; no automatic actor assignment.
SELECT gid,count(*),md5(string_agg(uid::text,',' ORDER BY uid)) AS membership_fingerprint
FROM res_groups_users_rel GROUP BY 1 ORDER BY 1;
SELECT module,name,res_id,noupdate FROM ir_model_data
WHERE module='quality_vataga' ORDER BY name;
SELECT id,key,value FROM ir_config_parameter
WHERE key='quality_vataga.equipment_inventory_field';

COMMIT;

-- AFTER UPGRADE ONLY: check every registry _sql_constraints entry against
-- pg_constraint, including convalidated; absence is a failure even if Odoo
-- logged a warning and continued. New nullable links on old records must stay
-- NULL; production_case_key defaults to original. No business records are
-- reclassified by this read-only file. Repeat comparisons without running tests
-- or cron between the two snapshots.
