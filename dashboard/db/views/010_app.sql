-- Views are re-created on every worker start (db/views/*.sql, in order), so change them here freely.
-- They read EFFECTIVE values (sheet value || dashboard edit), so dashboard edits show up everywhere at once.

DROP VIEW IF EXISTS app.v_machine CASCADE;
DROP VIEW IF EXISTS app.v_job CASCADE;

-- One row per job on the 4 job registers (LASER/UIC x PROJECT-MODIFICATION/STORE ISSUE).
CREATE VIEW app.v_job AS
WITH j AS (
    SELECT r.id AS row_id, t.id AS tab_id, t.slug AS tab_slug, t.title AS tab_title,
           CASE WHEN t.title ILIKE 'UIC%' THEN 'UIC' ELSE 'LASER' END AS unit,
           CASE WHEN t.title ILIKE '%STORE ISSUE%' THEN 'STORE ISSUE' ELSE 'PROJECT / MODIFICATION' END AS book,
           r.row_no, r.in_sheet, r.origin, (r.overrides <> '{}'::jsonb) AS edited, r.updated_at, r.edited_at,
           (r.data || r.overrides) AS v
    FROM core.sheet_row r
    JOIN core.sheet_tab t ON t.id = r.tab_id
    WHERE t.grp = 'jobs' AND t.title NOT ILIKE 'JOB PROGRESS%' AND NOT r.hidden
), x AS (
    SELECT j.*,
        core.blank(v->>'JOB NO')                               AS job_no,
        core.to_date(v->>'DATE')                               AS job_date,
        core.to_date(v->>'JOB START DATE')                     AS start_date,
        core.to_date(v->>'JOB END DATE')                       AS end_date,
        upper(core.blank(v->>'EQUIPMENT ID'))                  AS eqpt_id,
        core.blank(v->>'EQUIPMENT')                            AS equipment,
        core.blank(v->>'LOCATION')                             AS location,
        upper(regexp_replace(btrim(coalesce(v->>'WORK TYPE', '')), '\s+', ' ', 'g')) AS work_type_raw,
        upper(regexp_replace(btrim(coalesce(v->>'APPROVAL TYPE OF STORE ISSUE/PROJECT', '')), '\s+', ' ', 'g')) AS approval_type_raw,
        core.blank(v->>'WORK DESCRIPTION (SHORT)')             AS description,
        core.blank(v->>'DETAILS OF JOB')                       AS details,
        upper(core.blank(v->>'ACCOUNT POSTING TYPE'))          AS account_posting,
        core.to_num(v->>'APPROVED VALUE')                      AS approved_value,
        core.to_num(v->>'TOTAL VALUE')                         AS total_value,
        core.blank(v->>'WORK ORDER NO')                        AS work_order_no,
        core.blank(v->>'MATERIAL PO NO')                       AS material_po_no,
        core.blank(v->>'PROJECT NAME')                         AS project_name,
        core.to_bool(v->>'APPROVAL OF MD SIR')                 AS md_approved,
        core.to_date(v->>'APPROVAL DATE')                      AS approval_date,
        core.to_bool(v->>'FINAL APPROVAL OF MD SIR')           AS final_md_approved,
        core.to_date(v->>'FINAL APPROVAL DATE')                AS final_approval_date,
        core.blank(v->>'NAME')                                 AS requester,
        upper(core.blank(v->>'PROJECT STATUS'))                AS project_status,
        upper(core.blank(v->>'HO CLOSER'))                     AS ho_closer,
        upper(core.blank(v->>'job completion status'))         AS completion_status,
        core.blank(v->>'GRN NO')                               AS grn_no,
        core.blank(v->>'REMARKS')                              AS remarks,
        core.norm_name(v->>'EQUIPMENT')                        AS machine_norm
    FROM j
)
SELECT x.*,
    CASE replace(replace(replace(work_type_raw, 'MECAHNICAL', 'MECHANICAL'), 'GENEREL', 'GENERAL'), 'ELECTRICAL & MECHANICAL', 'MECHANICAL & ELECTRICAL')
        WHEN '' THEN NULL
        ELSE replace(replace(replace(work_type_raw, 'MECAHNICAL', 'MECHANICAL'), 'GENEREL', 'GENERAL'), 'ELECTRICAL & MECHANICAL', 'MECHANICAL & ELECTRICAL')
    END AS work_type,
    nullif(replace(approval_type_raw, '  ', ' '), '') AS approval_type,
    CASE
        WHEN project_status LIKE 'CANCEL%' OR ho_closer LIKE 'CANCEL%' OR completion_status LIKE 'CANCEL%' THEN 'CANCELLED'
        WHEN project_status LIKE 'CLOSE%' OR ho_closer IN ('CLOSED', 'CLOSE') OR completion_status LIKE 'CLOSED%'
             OR completion_status = 'COMPLETED' THEN 'CLOSED'
        WHEN md_approved IS NOT TRUE THEN 'PENDING MD APPROVAL'
        ELSE 'OPEN'
    END AS stage,
    CASE WHEN job_date IS NULL THEN NULL
         ELSE 'FY' || to_char(job_date - interval '3 months', 'YY') || '-' || to_char(job_date + interval '9 months', 'YY') END AS fy,
    date_trunc('month', job_date)::date AS month,
    m.norm_name AS machine_key,
    m.eqpt_id   AS machine_eqpt_id
FROM x
LEFT JOIN LATERAL (
    SELECT mm.norm_name, mm.eqpt_id FROM equipment.machine mm
    WHERE (x.eqpt_id IS NOT NULL AND mm.eqpt_id = x.eqpt_id) OR mm.norm_name = x.machine_norm
    ORDER BY (mm.eqpt_id = x.eqpt_id) DESC NULLS LAST
    LIMIT 1
) m ON true;

-- Machine master + live job statistics.
CREATE VIEW app.v_machine AS
SELECT m.*,
       coalesce(s.jobs, 0)        AS job_count,
       coalesce(s.open_jobs, 0)   AS open_jobs,
       coalesce(s.pending, 0)     AS pending_jobs,
       s.total_value, s.value_12m, s.last_job_date, s.last_job_no,
       coalesce(s.repair_jobs, 0) AS repair_jobs
FROM equipment.machine m
LEFT JOIN (
    SELECT machine_key,
           count(*) AS jobs,
           count(*) FILTER (WHERE stage = 'OPEN') AS open_jobs,
           count(*) FILTER (WHERE stage = 'PENDING MD APPROVAL') AS pending,
           sum(approved_value) AS total_value,
           sum(approved_value) FILTER (WHERE job_date >= current_date - 365) AS value_12m,
           max(job_date) AS last_job_date,
           (array_agg(job_no ORDER BY job_date DESC NULLS LAST))[1] AS last_job_no,
           count(*) FILTER (WHERE approval_type ILIKE '%REPAIR%') AS repair_jobs
    FROM app.v_job WHERE machine_key IS NOT NULL AND stage <> 'CANCELLED'
    GROUP BY machine_key
) s ON s.machine_key = m.norm_name;
