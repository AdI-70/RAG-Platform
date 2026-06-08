# Prompt Injection & Data Leakage Response

## Description
This runbook covers how to respond when the security filters detect repeated prompt injection attempts or when users report unauthorized data access.

## Symptoms
- High rate of `INJECTION_DETECTED` errors in the audit logs.
- User feedback indicating they received internal/restricted documents they should not have access to.
- Output scanner blocking responses due to sensitive data leakage.

## Triage Steps
1. **Identify the Source**
   - Export the audit logs using the Admin API: `GET /api/v1/admin/audit-logs/export`.
   - Filter by `action = query_blocked` or look at the user IDs generating the anomalous requests.

2. **Containment**
   - If a specific user is attempting to jailbreak the system maliciously, disable their account in the database:
     `UPDATE users SET is_active = false WHERE id = <user_id>;`
   - If there is an ACL bug leaking data, immediately bring the API down:
     `docker-compose stop api`

3. **Remediation**
   - Review the injected prompt. Update `app/core/security.py::scan_for_injection` with the new pattern.
   - If data was leaked, run an incident review to determine if the `ACLMapping` table was incorrectly seeded or if the `EXISTS` clause in `pipeline.py` was bypassed.
