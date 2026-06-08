# Data Retention Policy

## 1. Objective
Define the lifecycle for data generated and processed by the RAG platform to balance operational utility, cost efficiency, and legal/privacy obligations.

## 2. Retention Schedules

| Data Type | Storage Location | Retention Period | Deletion Mechanism |
| :--- | :--- | :--- | :--- |
| **Audit Logs** | PostgreSQL (`audit_logs`) | 12 Months | Automated cron job purges `timestamp < NOW() - 1 year`. Exported to cold storage (S3) prior to deletion for compliance. |
| **Query History** | PostgreSQL (`answers`) | 90 Days | Hard delete. Note: PII is redacted *before* insertion. |
| **Conversation Sessions** | PostgreSQL (`conversation_sessions`) | 30 Days | Soft delete after 30 days of inactivity. |
| **Long Term Memory** | PostgreSQL (`long_term_memories`) | Until Revoked | Users or Admins must explicitly delete preferences. |
| **Raw Documents** | Object Storage (`/storage`) | Tied to Document Lifecycle | Deleted immediately upon Document deletion in UI/API. |
| **Vector Embeddings** | PostgreSQL (`document_chunks`) | Tied to Document Lifecycle | Automatically cascade-deleted when parent Document is deleted. |
| **Redis Cache** | Redis | 1 Hour (TTL) | Evicted automatically by Redis TTL. |

## 3. Right to be Forgotten (GDPR/CCPA)
- Upon receiving a verified user deletion request, the `/api/v1/users/{id}/purge` endpoint is invoked.
- This endpoint forcefully cascade-deletes the user record, session history, memory, and anonymizes remaining audit logs by setting `user_id = NULL`.
