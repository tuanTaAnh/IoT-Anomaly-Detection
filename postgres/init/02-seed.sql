BEGIN;

INSERT INTO production_lines (line_id, line_name, factory_name) VALUES
    ('BER-L02', 'Cooling Line 02', 'Berlin Plant');

INSERT INTO machines (
    machine_id, line_id, machine_name, machine_type, manufacturer,
    model_name, model_revision, production_year, specifications
) VALUES
    ('P-07', 'BER-L02', 'Cooling Pump 07', 'Circulation pump',
     'Example Pumps', 'PX-200', 'B', 2019, '{"nominal_motor_rpm":1450}'),
    ('P-08', 'BER-L02', 'Cooling Pump 08', 'Circulation pump',
     'Example Pumps', 'PX-200', 'C', 2021, '{"nominal_motor_rpm":1480}');

INSERT INTO maintenance_tickets (
    ticket_id, machine_id, opened_at, symptom, confirmed_cause, resolution, closed_at, source_ref
) VALUES
    ('T-184', 'P-07', '2026-06-12 09:00+00', 'Vibration rose under steady load.',
     'Coupling misalignment', 'Vibration returned to its usual level after alignment.',
     '2026-06-12 14:00+00', 'Demo maintenance log'),
    ('T-209', 'P-07', '2026-09-03 08:00+00', 'Elevated vibration persisted at normal motor speed.',
     'Bearing wear', 'A technician confirmed wear during inspection and replaced the bearing.',
     '2026-09-03 11:00+00', 'Demo maintenance log'),
    ('T-216', 'P-08', '2026-09-18 13:00+00', 'Intermittent speed readings during steady operation.',
     'Loose speed sensor connector', 'Readings stabilized after the connector was secured.',
     '2026-09-18 15:00+00', 'Demo maintenance log');

COMMIT;
