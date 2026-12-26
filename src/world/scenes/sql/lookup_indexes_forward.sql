-- Lookup indexes Django cannot declare for us (#5802).
--
-- Applied by migration 0229 and listed in tools/build_schema.py's SQL_FILES, so a
-- migrated database and CI's built schema both have them. They live in SQL rather
-- than in each model's Meta because half of them sit on tables another package owns
-- (Evennia's objects and accounts, allauth's email addresses), and the pose table is
-- partitioned.
--
-- UPPER(col) is what Django's __iexact and __icontains compile to on PostgreSQL. A
-- plain index on the column cannot answer either one.

-- A name or an email typed in any capitals (__iexact).
CREATE INDEX IF NOT EXISTS arxii_persona_name_upper_idx
    ON arxii_persona (UPPER(name));
CREATE INDEX IF NOT EXISTS arxii_organization_name_upper_idx
    ON arxii_organization (UPPER(name));
CREATE INDEX IF NOT EXISTS objects_objectdb_key_upper_idx
    ON objects_objectdb (UPPER(db_key));
CREATE INDEX IF NOT EXISTS accounts_accountdb_username_upper_idx
    ON accounts_accountdb (UPPER(username));
CREATE INDEX IF NOT EXISTS accounts_accountdb_email_upper_idx
    ON accounts_accountdb (UPPER(email));
CREATE INDEX IF NOT EXISTS account_emailaddress_email_upper_idx
    ON account_emailaddress (UPPER(email));

-- A word inside a name (__icontains). pg_trgm ships with PostgreSQL and is a trusted
-- extension: a role with CREATE on the database may install it without being superuser.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX IF NOT EXISTS arxii_persona_name_trgm_idx
    ON arxii_persona USING gin (UPPER(name) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS arxii_kinsperson_name_trgm_idx
    ON arxii_kinsperson USING gin (UPPER(name) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS objects_objectdb_key_trgm_idx
    ON objects_objectdb USING gin (UPPER(db_key) gin_trgm_ops);

-- One place's conversation on the play page. Interaction.place asks Django for an
-- index, and partition_interaction_forward.sql dropped it. Every partition gets one,
-- the ones created later included.
CREATE INDEX IF NOT EXISTS arxii_inte_place_ts_idx
    ON arxii_interaction (place_id, "timestamp");
