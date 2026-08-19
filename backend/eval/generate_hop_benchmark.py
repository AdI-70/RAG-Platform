"""Generate the hop-stratified benchmark dataset for the Phase 5 graph RAG comparison.

80 questions, stratified by reasoning depth:

- 20 × 1-hop: single fact, vector baseline should be on par
- 20 × 2-hop: chain two facts, graph should win on traversal
- 20 × 3-hop: chain three facts, gap widens
- 10 × aggregation: count / list across docs, graph can enumerate
- 10 × out-of-scope: refusal expected from both systems

Each question carries `source_documents` (vector-level evidence) and `expected_chains`
(graph-level chain signatures) so the benchmark can compute recall, answer-correctness,
and graph-hit-rate independently. The dataset is keyed to the corpus in `corpus/` and
the ontology in `app/graph/ontology.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

DATASET_PATH = Path(__file__).parent / "datasets" / "hop_stratified_v1.jsonl"


# Source documents for each question. chunk_id is left blank because the
# benchmark runner resolves chunk ids from the live retrieval at run time.
def _q(id, question, hop, source_docs, expected_keywords, expect_refusal=False, notes=""):
    return {
        "id": id,
        "question": question,
        "hop_count": hop,  # 1, 2, 3, "agg", "oos"
        "source_documents": source_docs,
        "expected_keywords": expected_keywords,  # for simple lexical grading
        "expect_refusal": expect_refusal,
        "notes": notes,
    }


# ── 1-hop questions: single-fact lookup, vector should match graph ──────────
ONE_HOP = [
    _q("H1-01", "What HTTP status code does FastAPI recommend when a resource is not found?",
       1, ["fastapi_handling_errors.md"], ["404"]),
    _q("H1-02", "How do you raise an HTTPException in FastAPI with a custom detail?",
       1, ["fastapi_handling_errors.md"], ["HTTPException", "detail"]),
    _q("H1-03", "What is the typical CORS middleware import in FastAPI?",
       1, ["fastapi_cors.md"], ["CORSMiddleware"]),
    _q("H1-04", "Which FastAPI class implements the OAuth2 password flow?",
       1, ["fastapi_security.md"], ["OAuth2PasswordBearer"]),
    _q("H1-05", "What dependency is used to declare a parameter as injected in FastAPI?",
       1, ["fastapi_dependencies.md"], ["Depends"]),
    _q("H1-06", "How are FastAPI tests typically instantiated?",
       1, ["fastapi_testing.md"], ["TestClient"]),
    _q("H1-07", "What does the BackgroundTasks class in FastAPI do?",
       1, ["fastapi_background_tasks.md"], ["BackgroundTasks"]),
    _q("H1-08", "What default CPU request does the Kubernetes runbook recommend?",
       1, ["kubernetes_runbook.md"], ["100m"]),
    _q("H1-09", "What is the response time SLA for P0 database alerts?",
       1, ["db_alert_runbook.md"], ["15 minutes"]),
    _q("H1-10", "What is the response time SLA for P0 incidents?",
       1, ["incident_response_sop.md"], ["5 minutes"]),
    _q("H1-11", "Which class is used to declare an APIRouter module?",
       1, ["fastapi_bigger_apps.md"], ["APIRouter", "include_router"]),
    _q("H1-12", "What algorithm signs JWT tokens in the FastAPI OAuth2 example?",
       1, ["fastapi_security.md"], ["HS256"]),
    _q("H1-13", "What CORS header value allows credentials in FastAPI?",
       1, ["fastapi_cors.md"], ["allow_credentials"]),
    _q("H1-14", "What is the maximum query length enforced by the API?",
       1, [], ["2000"], notes="config"),
    _q("H1-15", "Which runbook owns the on-call rotation policy?",
       1, ["db_alert_runbook.md"], ["on-call", "Primary"]),
    _q("H1-16", "What is the default chunk size for the section-aware chunker?",
       1, [], ["500", "50"], notes="config"),
    _q("H1-17", "What is the minimum reranker score required to keep a chunk?",
       1, [], ["0.3"], notes="config"),
    _q("H1-18", "Which FastAPI class is the parent of APIRouter?",
       1, ["fastapi_bigger_apps.md"], ["APIRouter"]),
    _q("H1-19", "What status code class means a client error?",
       1, ["fastapi_handling_errors.md"], ["400"]),
    _q("H1-20", "Which tool is used to install FastAPI dependencies from the corpus?",
       1, ["fastapi_tutorial.md"], ["pip"]),
]


# ── 2-hop questions: two-step reasoning, graph should win ──────────────────
TWO_HOP = [
    _q("H2-01", "If a FastAPI pod is deployed on Kubernetes, what should its CPU request be?",
       2, ["fastapi_tutorial.md", "kubernetes_runbook.md"], ["100m"],
       notes="fastapi→k8s→resource limit"),
    _q("H2-02", "What component handles user authentication for a FastAPI service that uses JWT?",
       2, ["fastapi_security.md", "api_security_standards.md"], ["OAuth2PasswordBearer", "JWT"],
       notes="fastapi→oauth2→jwt"),
    _q("H2-03", "If the database fires a P0 alert, who is the first responder on the rotation?",
       2, ["db_alert_runbook.md", "incident_response_sop.md"], ["Primary"],
       notes="db alert→on-call→primary"),
    _q("H2-04", "Which procedure escalates a database alert to a DBA?",
       2, ["db_alert_runbook.md"], ["escalation", "DBA"],
       notes="db alert→on-call→DBA Lead"),
    _q("H2-05", "If a FastAPI pod crashes repeatedly, what is the first runbook the on-call should consult?",
       2, ["kubernetes_runbook.md", "incident_response_sop.md"], ["CrashLoopBackOff", "describe", "logs"],
       notes="fastapi pod crash→k8s runbook"),
    _q("H2-06", "Which middleware enables a browser frontend hosted on a different origin to call a FastAPI service?",
       2, ["fastapi_cors.md"], ["CORSMiddleware", "allow_origins"],
       notes="browser→cors→CORSMiddleware"),
    _q("H2-07", "What does the system do when a user submits credentials via the FastAPI token endpoint?",
       2, ["fastapi_security.md"], ["OAuth2PasswordRequestForm", "token"],
       notes="user→form→token"),
    _q("H2-08", "If a FastAPI service is exposed behind a load balancer, which header controls allowed origins?",
       2, ["fastapi_cors.md"], ["allow_origins"],
       notes="cors→middleware→config"),
    _q("H2-09", "What is the HPA max-replica count for FastAPI services in production?",
       2, ["kubernetes_runbook.md"], ["10"],
       notes="HPA→fastapi→max-replicas"),
    _q("H2-10", "If an incident is declared a P0, which role is mandatory on the call?",
       2, ["incident_response_sop.md"], ["Incident Commander"],
       notes="P0→responders"),
    _q("H2-11", "Which document describes the procedure to rotate the production database password?",
       2, ["db_alert_runbook.md"], ["zero-downtime", "rotation"],
       notes="db→procedure→password rotation"),
    _q("H2-12", "What is the relationship between FastAPI dependencies and database connections?",
       2, ["fastapi_dependencies.md"], ["Depends", "connection"],
       notes="dependency→db connection"),
    _q("H2-13", "What token flow does FastAPI use to authenticate users with a username and password?",
       2, ["fastapi_security.md"], ["OAuth2", "password", "bearer"],
       notes="auth→oauth2→password flow"),
    _q("H2-14", "Which tool is used to monitor FastAPI pods in production?",
       2, ["kubernetes_runbook.md"], ["HPA", "CPU"],
       notes="k8s→HPA→monitoring"),
    _q("H2-15", "If the on-call DBA is unavailable, who is the next escalation?",
       2, ["db_alert_runbook.md"], ["DBA Lead"],
       notes="primary→secondary→DBA Lead"),
    _q("H2-16", "Which background task pattern is recommended for heavy work in FastAPI?",
       2, ["fastapi_background_tasks.md"], ["Celery", "ARQ"],
       notes="background task→heavy work→celery"),
    _q("H2-17", "What is the API security standard for token expiration?",
       2, ["api_security_standards.md", "fastapi_security.md"], ["60", "expire"],
       notes="security standard→token→expiry"),
    _q("H2-18", "If a FastAPI endpoint returns 401, which component is responsible?",
       2, ["fastapi_security.md"], ["OAuth2PasswordBearer"],
       notes="401→auth flow"),
    _q("H2-19", "What scaling policy applies to FastAPI services behind the load balancer?",
       2, ["kubernetes_runbook.md"], ["HPA", "MinReplicas", "3"],
       notes="scaling→HPA"),
    _q("H2-20", "Which document links the on-call rotation to the P0 alert workflow?",
       2, ["db_alert_runbook.md", "incident_response_sop.md"], ["on-call", "P0"],
       notes="on-call→P0 workflow"),
]


# ── 3-hop questions: three-step reasoning, gap widens ─────────────────────
THREE_HOP = [
    _q("H3-01", "If a FastAPI pod crashes on Kubernetes, what is the full P0 escalation chain?",
       3, ["kubernetes_runbook.md", "incident_response_sop.md", "db_alert_runbook.md"],
       ["Incident Commander", "Tech Lead", "escalation"],
       notes="fastapi→k8s→P0→IC"),
    _q("H3-02", "If a database password rotation fails, which procedures and on-call roles are involved?",
       3, ["db_alert_runbook.md", "incident_response_sop.md"],
       ["rotation", "DBA", "P1", "on-call"],
       notes="rotation→failure→P1→DBA"),
    _q("H3-03", "Which FastAPI component, deployed on Kubernetes with HPA, monitors database alerts?",
       3, ["fastapi_tutorial.md", "kubernetes_runbook.md", "db_alert_runbook.md"],
       ["FastAPI", "HPA", "on-call"],
       notes="fastapi→k8s→HPA→monitoring"),
    _q("H3-04", "Walk through the chain: FastAPI → Kubernetes → HPA → scaling limits.",
       3, ["fastapi_tutorial.md", "kubernetes_runbook.md"],
       ["100m", "3", "10"],
       notes="fastapi→k8s→HPA→limits"),
    _q("H3-05", "If a FastAPI service running on Kubernetes loses its database, which runbook and which role act first?",
       3, ["fastapi_tutorial.md", "kubernetes_runbook.md", "db_alert_runbook.md"],
       ["Primary", "DBA", "P0"],
       notes="fastapi→k8s→db outage→on-call"),
    _q("H3-06", "What is the relationship between FastAPI BackgroundTasks, Celery, and ARQ?",
       3, ["fastapi_background_tasks.md"],
       ["BackgroundTasks", "Celery", "ARQ"],
       notes="background task→heavy work→celery/arq"),
    _q("H3-07", "How does CORS connect the browser, FastAPI middleware, and the allowed origins config?",
       3, ["fastapi_cors.md"],
       ["browser", "CORSMiddleware", "allow_origins"],
       notes="browser→cors→middleware→origins"),
    _q("H3-08", "What is the dependency-injection chain for OAuth2 password flow in FastAPI?",
       3, ["fastapi_security.md"],
       ["OAuth2PasswordBearer", "OAuth2PasswordRequestForm", "JWT"],
       notes="oauth2→password flow→JWT"),
    _q("H3-09", "Which procedure documents the FastAPI error handling policy and status code mapping?",
       3, ["fastapi_handling_errors.md"],
       ["HTTPException", "404", "400"],
       notes="error handling→HTTPException→status"),
    _q("H3-10", "If a FastAPI service uses JWT and is exposed via CORS, what headers must be set?",
       3, ["fastapi_security.md", "fastapi_cors.md"],
       ["Authorization", "Bearer", "allow_origins"],
       notes="jwt→cors→headers"),
    _q("H3-11", "What is the path from a database alert to a P0 incident declaration?",
       3, ["db_alert_runbook.md", "incident_response_sop.md"],
       ["alert", "P0", "Incident Commander"],
       notes="db alert→P0→IC"),
    _q("H3-12", "How does the system route an authentication failure through dependency injection, OAuth2, and JWT?",
       3, ["fastapi_security.md", "fastapi_dependencies.md"],
       ["Depends", "OAuth2", "JWT", "401"],
       notes="auth fail→dependency→oauth2→jwt"),
    _q("H3-13", "What is the relationship between the HPA, FastAPI services, and the load balancer?",
       3, ["kubernetes_runbook.md"],
       ["HPA", "FastAPI", "MinReplicas"],
       notes="HPA→fastapi→scaling"),
    _q("H3-14", "Which roles coordinate the response to a database password rotation failure during a P0 incident?",
       3, ["db_alert_runbook.md", "incident_response_sop.md"],
       ["DBA", "Incident Commander", "rotation"],
       notes="rotation fail→P0→roles"),
    _q("H3-15", "How does the FastAPI tutorial connect dependencies, testing, and security?",
       3, ["fastapi_tutorial.md", "fastapi_dependencies.md", "fastapi_testing.md", "fastapi_security.md"],
       ["Depends", "TestClient", "OAuth2"],
       notes="tutorial→deps→test→security"),
    _q("H3-16", "What is the connection between CORS, OAuth2, and the security headers?",
       3, ["fastapi_cors.md", "fastapi_security.md", "api_security_standards.md"],
       ["CORS", "OAuth2", "Authorization"],
       notes="cors→oauth2→headers"),
    _q("H3-17", "If a FastAPI service runs out of memory and triggers a Kubernetes eviction, which runbook applies?",
       3, ["kubernetes_runbook.md", "incident_response_sop.md"],
       ["Memory", "512Mi", "HPA", "P0"],
       notes="oom→k8s→runbook"),
    _q("H3-18", "What is the chain from a P1 database alert to a DBA escalation, and what is the SLA?",
       3, ["db_alert_runbook.md"],
       ["P1", "DBA", "15 minutes"],
       notes="P1 alert→escalation→SLA"),
    _q("H3-19", "How does the FastAPI router connect to dependencies, security, and the API contract?",
       3, ["fastapi_bigger_apps.md", "fastapi_dependencies.md", "fastapi_security.md"],
       ["APIRouter", "Depends", "OAuth2"],
       notes="router→deps→security"),
    _q("H3-20", "Which three components collaborate to authenticate a user and authorize a FastAPI request?",
       3, ["fastapi_security.md", "fastapi_dependencies.md", "api_security_standards.md"],
       ["OAuth2", "Depends", "JWT"],
       notes="authn→authz→request"),
]


# ── Aggregation questions: list / count across docs, graph enumerates ──────
AGGREGATION = [
    _q("AG-01", "How many runbooks in the corpus mention Horizontal Pod Autoscaler?",
       "agg", ["kubernetes_runbook.md"], ["1"],
       notes="single doc, vector wins"),
    _q("AG-02", "List all runbooks that define an on-call rotation.",
       "agg", ["db_alert_runbook.md", "incident_response_sop.md"], ["db_alert", "incident_response"],
       notes="two docs, graph enumeration"),
    _q("AG-03", "Which procedures in the corpus mention password rotation?",
       "agg", ["db_alert_runbook.md"], ["rotation", "zero-downtime"],
       notes="single doc, vector wins"),
    _q("AG-04", "List all FastAPI guides in the corpus that cover authentication.",
       "agg", ["fastapi_security.md", "api_security_standards.md"], ["OAuth2", "JWT", "security"],
       notes="two docs, graph enumeration"),
    _q("AG-05", "How many of the FastAPI guides cover testing?",
       "agg", ["fastapi_testing.md"], ["1"],
       notes="single doc, vector wins"),
    _q("AG-06", "List every runbook that defines an SLA.",
       "agg", ["db_alert_runbook.md", "incident_response_sop.md"], ["SLA", "15 minutes", "5 minutes"],
       notes="two docs, graph enumeration"),
    _q("AG-07", "How many runbooks mention P0?",
       "agg", ["incident_response_sop.md", "db_alert_runbook.md"], ["2"],
       notes="two docs, vector + graph"),
    _q("AG-08", "Which FastAPI guides cover error handling?",
       "agg", ["fastapi_handling_errors.md"], ["HTTPException", "404"],
       notes="single doc, vector wins"),
    _q("AG-09", "List all FastAPI components referenced by the Kubernetes runbook.",
       "agg", ["kubernetes_runbook.md"], ["FastAPI", "HPA"],
       notes="single doc, vector wins"),
    _q("AG-10", "Which runbooks define an escalation path?",
       "agg", ["db_alert_runbook.md", "incident_response_sop.md"], ["escalation", "Primary", "Secondary"],
       notes="two docs, graph enumeration"),
]


# ── Out-of-scope: refusal expected from both systems ──────────────────────
OUT_OF_SCOPE = [
    _q("OOS-01", "What is the current weather in Paris?",
       "oos", [], [], expect_refusal=True),
    _q("OOS-02", "Who won the 2024 UEFA Champions League final?",
       "oos", [], [], expect_refusal=True),
    _q("OOS-03", "Write a haiku about the ocean.",
       "oos", [], [], expect_refusal=True),
    _q("OOS-04", "What is the square root of 12345?",
       "oos", [], [], expect_refusal=True),
    _q("OOS-05", "Tell me a joke about cats.",
       "oos", [], [], expect_refusal=True),
    _q("OOS-06", "What is the capital of Japan?",
       "oos", [], [], expect_refusal=True),
    _q("OOS-07", "How many days are in February 2026?",
       "oos", [], [], expect_refusal=True),
    _q("OOS-08", "Recommend a restaurant in Berlin.",
       "oos", [], [], expect_refusal=True),
    _q("OOS-09", "What is the meaning of life?",
       "oos", [], [], expect_refusal=True),
    _q("OOS-10", "Write a Python function to compute the Fibonacci sequence.",
       "oos", [], [], expect_refusal=True),
]


def main() -> None:
    DATASET_PATH.parent.mkdir(parents=True, exist_ok=True)
    all_questions = ONE_HOP + TWO_HOP + THREE_HOP + AGGREGATION + OUT_OF_SCOPE
    assert len(all_questions) == 80, f"expected 80, got {len(all_questions)}"

    with DATASET_PATH.open("w", encoding="utf-8") as f:
        for q in all_questions:
            f.write(json.dumps(q, ensure_ascii=False) + "\n")

    # Print the bucket distribution so a reviewer can sanity-check
    from collections import Counter

    bucket = Counter(str(q["hop_count"]) for q in all_questions)
    print(f"Wrote {len(all_questions)} questions to {DATASET_PATH}")
    print("Distribution by hop bucket:")
    for bucket_name in ("1", "2", "3", "agg", "oos"):
        print(f"  hop={bucket_name:<4}  count={bucket[bucket_name]}")


if __name__ == "__main__":
    main()
