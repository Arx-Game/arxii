-- Reverse of plain_names_forward.sql (#6285).
DROP INDEX IF EXISTS objects_objectdb_key_plain_trgm_idx;
DROP INDEX IF EXISTS arxii_kinsperson_name_plain_trgm_idx;
DROP INDEX IF EXISTS arxii_persona_name_plain_trgm_idx;
DROP INDEX IF EXISTS objects_objectdb_key_plain_idx;
DROP INDEX IF EXISTS arxii_persona_name_plain_idx;
DROP FUNCTION IF EXISTS arxii_plain_name(text);
