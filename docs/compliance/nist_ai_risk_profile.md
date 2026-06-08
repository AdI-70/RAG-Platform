# NIST AI RMF Risk Profile

## 1. System Overview
- **System Name**: Enterprise RAG Platform
- **Intended Use**: Internal assistant for querying engineering documentation, RFCs, and runbooks.
- **Out of Scope Use**: Providing medical/legal advice, making automated hiring decisions, direct interaction with external customers.

## 2. Risk Assessment (Map & Measure)

### 2.1 Hallucination Risk
- **Impact**: Moderate. Could lead to engineers executing incorrect deployment steps.
- **Mitigation (Manage)**: 
  - Strict Cross-Encoder reranking ensures only high-relevance chunks are passed to the context window.
  - The `CitationVerifierAgent` acts as an independent evaluator, blocking answers that contain un-cited facts.
- **Measurement**: Offline evals track `hallucination_rate` on every PR. CI pipeline blocks releases if rate > 3%.

### 2.2 Prompt Injection / Adversarial Abuse
- **Impact**: High. Attackers could attempt to extract restricted documents or alter the system's instructions.
- **Mitigation (Manage)**:
  - Input passes through `PolicyGuardAgent` (`scan_for_injection`) to intercept jailbreaks.
  - LLM strictly lacks direct database access. Retrieval ACLs are enforced by the database layer (`EXISTS` clauses) *before* chunks reach the prompt.
- **Measurement**: Evaluated continuously via the `feedback_flywheel` and scheduled red-team drills.

### 2.3 Data Leakage / Privacy
- **Impact**: High. Leaking confidential data to unauthorized employees.
- **Mitigation (Manage)**:
  - Document-level RBAC is applied at the SQL query level.
  - PII scrubbing on all inputs and outputs.
- **Measurement**: Log audits and regular access-control reviews.

## 3. Governance
All major prompt, model, or retrieval logic changes must pass the automated GitHub Action evaluation gate. System drift is monitored via Prometheus dashboards (p95 Latency, Token Usage).
