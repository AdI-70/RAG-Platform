# Post-Incident Review (PIR) Template

## Incident Details
- **Date/Time of Incident**: 
- **Duration**:
- **Severity (P0-P3)**:
- **Lead Investigator**:

## What Happened?
*(A brief, non-technical summary of the incident)*

## Timeline
- **00:00** - Incident started
- **00:05** - Alert triggered via Grafana
- **00:10** - Engineer acknowledged
- **00:45** - Incident mitigated

## Root Cause Analysis (5 Whys)
1. Why did the model leak sensitive data? -> Because the document was tagged 'public'.
2. Why was it tagged 'public'? -> Because the ingestion script defaulted to 'public' on error.
3. Why did it default to 'public'? -> The `Document` model had a fallback mechanism that wasn't strict.
4. Why wasn't it caught in CI? -> The adversarial test suite lacked a "default fallback" test case.
5. Why wasn't it caught in staging? -> We didn't simulate upload errors.

## Impact
- **Users Affected**:
- **Data Exposed**:
- **Cost Incurred**:

## Action Items (The "Flywheel")
| Action | Owner | Ticket |
| :--- | :--- | :--- |
| Add new adversarial test case to `eval_v1.jsonl` | Security Eng | TKT-123 |
| Update `documents.py` to default to `restricted` on error | Backend Eng | TKT-124 |
| Run data classification script across all existing chunks | Data Eng | TKT-125 |
