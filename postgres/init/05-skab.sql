BEGIN;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'incidents'
          AND column_name = 'simulated_fault_category'
    ) THEN
        ALTER TABLE incidents RENAME COLUMN simulated_fault_category TO alert_category;
    END IF;
END $$;

ALTER TABLE machines
    ALTER COLUMN manufacturer DROP NOT NULL,
    ALTER COLUMN model_name DROP NOT NULL,
    ALTER COLUMN model_revision DROP NOT NULL,
    ALTER COLUMN production_year DROP NOT NULL;

INSERT INTO production_lines (line_id, line_name, factory_name)
VALUES ('SKAB-LOOP-01', 'Water Circulation Testbed', 'Skoltech')
ON CONFLICT (line_id) DO NOTHING;

INSERT INTO machines (machine_id, line_id, machine_name, machine_type, specifications)
VALUES ('PUMP-01', 'SKAB-LOOP-01', 'SKAB circulation pump', 'Water circulation pump',
        '{"dataset":"SKAB","source":"https://doi.org/10.34740/KAGGLE/DSV/1693952","asset_id_origin":"Project-assigned ID for replay"}')
ON CONFLICT (machine_id) DO NOTHING;

INSERT INTO maintenance_tickets (ticket_id, machine_id, opened_at, symptom, confirmed_cause, resolution, closed_at, source_ref)
VALUES
    ('SKAB-DEMO-01', 'PUMP-01', '2020-01-10 09:00+00', 'Intermittent flow readings during steady operation.',
     'Flow measurement signal dropout', 'Reviewed sensor diagnostics and confirmed stable readings after a scheduled inspection.',
     '2020-01-10 11:00+00', 'Synthetic demo maintenance record'),
    ('SKAB-DEMO-02', 'PUMP-01', '2020-01-15 09:00+00', 'Motor temperature rose while fluid temperature stayed stable.',
     'Reduced ventilation during a fictional maintenance exercise', 'Compared temperature and current trends after scheduled maintenance.',
     '2020-01-15 11:00+00', 'Synthetic demo maintenance record')
ON CONFLICT (ticket_id) DO NOTHING;

COMMIT;
