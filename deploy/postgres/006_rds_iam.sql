-- Explicit RDS DBA operation ONLY, after principal/ACL bootstrap. Not an app migration.
-- RDS authentication membership confers no application object privileges.
BEGIN;
DO $$ DECLARE principal text; BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='rds_iam' AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole) THEN
  RAISE EXCEPTION 'Verified RDS IAM role unavailable';
 END IF;
 FOREACH principal IN ARRAY ARRAY['cf_project','cf_infrastructure','cf_deployment','cf_aiops','cf_finops_project','cf_finops_audit','cf_drift','cf_inference','cf_migrator'] LOOP
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=principal AND rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls AND NOT rolinherit) THEN
   RAISE EXCEPTION 'Unsafe/missing database principal';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member JOIN pg_roles parent ON parent.oid=m.roleid WHERE r.rolname=principal AND parent.rolname<>'rds_iam') THEN
   RAISE EXCEPTION 'Unexpected database role membership';
  END IF;
  EXECUTE format('GRANT rds_iam TO %I WITH ADMIN FALSE, INHERIT FALSE, SET FALSE',principal);
  EXECUTE format('ALTER ROLE %I PASSWORD NULL',principal);
 END LOOP;
END $$;
COMMIT;
