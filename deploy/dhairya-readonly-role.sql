-- Read-only role that CapitUp's GMC import uses to read dhAIrya.
-- Run as a dhAIrya admin in psql, connected to the dhAIrya database:
--     psql "$DHAIRYA_ADMIN_URL" -f deploy/dhairya-readonly-role.sql
--     \password capitup_reader          -- psql asks for the password; it never goes in a file or a chat
-- If dhAIrya's tables are not in the "public" schema, change "public" below and set DHAIRYA_SCHEMA to match.
-- It can read only the columns the importer uses: no claims, CD balances, documents, users or audit tables.

CREATE ROLE capitup_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT CONNECTION LIMIT 3;
ALTER ROLE capitup_reader SET default_transaction_read_only = on;
ALTER ROLE capitup_reader SET statement_timeout = '60s';

GRANT USAGE ON SCHEMA public TO capitup_reader;
SET search_path TO public;

-- Employer (one row per client company)
GRANT SELECT (id, code, name, "corporateGroup", "gstNumber", status) ON "Tenant" TO capitup_reader;
-- Master GMC policy and its benefits
GRANT SELECT (id, "tenantId", "policyNumber", "policyName", "insurerName", "tpaName", "startDate", "endDate",
              status, "baseSumInsured", "benefitsJson") ON "Policy" TO capitup_reader;
-- Room rent, co-pay and sub-limit rules
GRANT SELECT ("policyId", "ruleKey", "ruleValue", "isActive") ON "PolicyRule" TO capitup_reader;
-- Employees: what the employee ID + date of birth match and the e-card need (phone and UHID stay encrypted)
GRANT SELECT (id, "tenantId", "employeeId", name, dob, gender, email, phone, uhid) ON "MemberIdentity" TO capitup_reader;
-- Who is covered on which policy today
GRANT SELECT (id, "tenantId", "policyId", "identityId", relationship, status, "sumInsured", doj, dos)
    ON "ActiveRegistry" TO capitup_reader;
