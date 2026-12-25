-- Reverse of lookup_indexes_forward.sql (#5802).
-- Not listed in tools/build_schema.py's SQL_FILES: build_schema.py only builds forward.
-- pg_trgm stays installed: something else may have come to use it.
DROP INDEX IF EXISTS arxii_inte_place_ts_idx;
DROP INDEX IF EXISTS objects_objectdb_key_trgm_idx;
DROP INDEX IF EXISTS arxii_kinsperson_name_trgm_idx;
DROP INDEX IF EXISTS arxii_persona_name_trgm_idx;
DROP INDEX IF EXISTS account_emailaddress_email_upper_idx;
DROP INDEX IF EXISTS accounts_accountdb_email_upper_idx;
DROP INDEX IF EXISTS accounts_accountdb_username_upper_idx;
DROP INDEX IF EXISTS objects_objectdb_key_upper_idx;
DROP INDEX IF EXISTS arxii_organization_name_upper_idx;
DROP INDEX IF EXISTS arxii_persona_name_upper_idx;
