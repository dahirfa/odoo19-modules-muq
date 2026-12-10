-- Run by `odoo-bin neutralize` on copies of the database:
-- never push to real customers' phones from a test copy.
DELETE FROM ir_config_parameter WHERE key = 'mgs_app.fcm_service_account';
UPDATE mgs_app_device SET active = false;
UPDATE mgs_app_announcement SET state = 'cancel' WHERE state = 'scheduled';
