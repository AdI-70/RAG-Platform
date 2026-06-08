# Data Classification Policy

## 1. Overview
This policy defines how data ingested into the Enterprise RAG Platform is classified, handled, and scoped. The retrieval and generation agents strictly adhere to these classifications via Database-level Access Control Lists (ACLs).

## 2. Classification Levels

### Level 1: Public (`public`)
- **Definition**: Information intended for broad distribution.
- **Access**: Available to all authenticated users in the tenant.
- **Handling**: Safe for LLM processing without redaction.
- **Examples**: Public API documentation, open-source runbooks, HR holidays.

### Level 2: Internal (`internal`)
- **Definition**: Default classification for company operations. Not for public release.
- **Access**: Requires `viewer` role or higher.
- **Handling**: Standard PII redaction applies before logging.
- **Examples**: Engineering RFCs, internal API specs, meeting notes.

### Level 3: Confidential (`confidential`)
- **Definition**: Sensitive business information that would cause harm if leaked.
- **Access**: Explicit document-level ACL mapping required (e.g., specific departments or managers).
- **Handling**: Strict injection scanning applied; queries and responses heavily scrubbed.
- **Examples**: Unreleased product designs, internal financial metrics.

### Level 4: Restricted (`restricted`)
- **Definition**: Highly sensitive regulated data (e.g., PHI, PCI, source code with secrets).
- **Access**: Strictly limited to `security` or specific named roles.
- **Handling**: Cannot be routed to third-party LLMs (e.g., OpenAI). Must use self-hosted or strictly VPC-bound models (e.g., Google Private Service Connect).
- **Examples**: Production incident post-mortems involving PII, raw database dumps.

## 3. Enforcement
- **Ingestion**: Documents must be tagged with a sensitivity level during the upload API call.
- **Retrieval**: The `app.retrieval.pipeline` enforces these levels by automatically dropping vector matches that violate the user's role mapping.
