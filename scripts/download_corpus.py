import os
import urllib.request
from pathlib import Path

CORPUS_DIR = Path(__file__).parent.parent / "corpus"

DOCS = [
    ("fastapi_tutorial.md", "https://raw.githubusercontent.com/tiangolo/fastapi/master/docs/en/docs/tutorial/index.md"),
    ("fastapi_dependencies.md", "https://raw.githubusercontent.com/tiangolo/fastapi/master/docs/en/docs/tutorial/dependencies/index.md"),
    ("fastapi_security.md", "https://raw.githubusercontent.com/tiangolo/fastapi/master/docs/en/docs/tutorial/security/index.md"),
    ("fastapi_background_tasks.md", "https://raw.githubusercontent.com/tiangolo/fastapi/master/docs/en/docs/tutorial/background-tasks.md"),
    ("fastapi_cors.md", "https://raw.githubusercontent.com/tiangolo/fastapi/master/docs/en/docs/tutorial/cors.md"),
    ("fastapi_testing.md", "https://raw.githubusercontent.com/tiangolo/fastapi/master/docs/en/docs/tutorial/testing.md"),
    ("fastapi_bigger_apps.md", "https://raw.githubusercontent.com/tiangolo/fastapi/master/docs/en/docs/tutorial/bigger-applications.md"),
    ("fastapi_handling_errors.md", "https://raw.githubusercontent.com/tiangolo/fastapi/master/docs/en/docs/tutorial/handling-errors.md"),
]

# Synthetic documents for SRE / Runbooks
SYNTHETIC_DOCS = {
    "db_alert_runbook.md": """# Database Alert Runbook

## On-Call Rotation
The on-call rotation handles all P0 and P1 database alerts. Escalation path: Primary -> Secondary -> DBA Lead.
SLA for response time is 15 minutes.

## Password Rotation
To rotate the database password in production, use the zero-downtime rotation process...
""",
    "incident_response_sop.md": """# Incident Response SOP

## P0 Incidents
A P0 incident is a complete outage of a critical system.
Response time SLA: 5 minutes.
Required responders: Incident Commander, Comms Lead, Tech Lead.
""",
    "kubernetes_runbook.md": """# Kubernetes Runbook

## Resource Limits
All production pods must have CPU and memory limits set.
Example: CPU request 100m, limit 500m. Memory request 256Mi, limit 512Mi.

## Horizontal Pod Autoscaler (HPA)
Use HPA to scale FastAPI services based on target CPU. MinReplicas: 3, MaxReplicas: 10.
""",
    "api_security_standards.md": """# API Security Standards

## HTTP Headers
All API responses must include:
- X-Frame-Options: DENY
- Content-Security-Policy: default-src 'self'

## Rate Limiting
FastAPI services must implement rate limiting using token bucket middleware.
Default limit: 100 requests per minute per IP.
"""
}

def download_docs():
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    
    for filename, url in DOCS:
        filepath = CORPUS_DIR / filename
        print(f"Downloading {url}...")
        try:
            urllib.request.urlretrieve(url, filepath)
        except Exception as e:
            print(f"Failed to download {url}: {e}")
            
    for filename, content in SYNTHETIC_DOCS.items():
        filepath = CORPUS_DIR / filename
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"Created synthetic doc {filename}")

if __name__ == "__main__":
    download_docs()
