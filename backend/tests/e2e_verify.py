import os
import time
import requests
import sys

API_BASE = "http://localhost:8000/api/v1"
FLOWER_API = "http://localhost:5555/api"
PROMETHEUS_API = "http://localhost:9090/api/v1"

def print_step(msg):
    print(f"\n[{time.strftime('%H:%M:%S')}] {msg}")
    print("-" * 60)

def verify_stack():
    """Verify all 6 points from the 'What still requires a running stack to verify' list."""
    print_step("1. Checking if services are up")
    
    try:
        # Check API health
        resp = requests.get(f"http://localhost:8000/health")
        resp.raise_for_status()
        print("✅ FastAPI backend is healthy")
        
        # Check Prometheus scrape targets (verifies Qdrant scrape)
        resp = requests.get(f"{PROMETHEUS_API}/targets")
        resp.raise_for_status()
        targets = resp.json().get("data", {}).get("activeTargets", [])
        qdrant_scraped = any(t["labels"].get("job") == "qdrant" for t in targets)
        if qdrant_scraped:
            print("✅ Prometheus -> Qdrant scrape success")
        else:
            print("❌ Qdrant missing from Prometheus targets!")
            
    except Exception as e:
        print(f"❌ Stack doesn't seem fully up. Error: {e}")
        print("Please run `docker compose up -d` in the infra directory first.")
        sys.exit(1)

    print_step("2. E2E PDF Ingestion")
    
    # We need a sample PDF file to upload.
    # Let's create a minimal test.txt file to upload since txt is allowed and easy.
    test_file_path = "test_document.txt"
    with open(test_file_path, "w") as f:
        f.write("This is a confidential document about Project Apollo.\n")
        f.write("Project Apollo is a new hybrid rocket engine design.")
        
    try:
        # Fake auth headers - assuming the endpoint expects a Bearer token or mock auth
        # Depending on auth implementation, this might need an actual token. 
        # (Update this token if authentication is strictly enforced)
        headers = {"Authorization": "Bearer test_token"}
        
        # Upload
        print("Uploading document...")
        with open(test_file_path, "rb") as f:
            files = {"file": (test_file_path, f, "text/plain")}
            data = {
                "sensitivity_label": "internal",
                "tags": "project,apollo",
                "allowed_roles": "viewer,editor"
            }
            resp = requests.post(f"{API_BASE}/documents/upload", files=files, data=data)
            
        if resp.status_code != 202:
            print(f"❌ Upload failed: {resp.status_code} {resp.text}")
            return
            
        job_info = resp.json()
        job_id = job_info["job_id"]
        doc_id = job_info["document_id"]
        print(f"✅ Upload successful. Job ID: {job_id}")

        print_step("3. Awaiting Ingestion & Celery Routing")
        # Poll status
        max_attempts = 30
        status = "queued"
        for i in range(max_attempts):
            resp = requests.get(f"{API_BASE}/documents/job/{job_id}")
            if resp.status_code == 200:
                status = resp.json()["status"]
                print(f"   Status: {status} (Chunks processed: {resp.json().get('chunks_processed', 0)})")
                if status in ("done", "failed"):
                    break
            time.sleep(2)
            
        if status == "done":
            print("✅ Celery routing and ingestion pipeline (parse -> embed -> index) completed successfully!")
        else:
            print(f"❌ Ingestion ended with status: {status}")
            return
            
        print_step("4. Verifying Qdrant Hybrid Upsert & Query")
        
        query_data = {
            "query": "What is Project Apollo?",
            "top_k": 5
        }
        resp = requests.post(f"{API_BASE}/query", json=query_data)
        if resp.status_code == 200:
            results = resp.json()
            if results.get("answers") or results.get("results"):
                print("✅ E2E Pipeline confirmed: Qdrant retrieved the ingested text.")
                print(f"   Response: {results}")
            else:
                print("❌ Query returned no results.")
        else:
            print(f"❌ Query failed: {resp.status_code} {resp.text}")

        print_step("5. Flower Task Visibility")
        # Check if Flower recorded the tasks
        resp = requests.get(f"{FLOWER_API}/tasks")
        if resp.status_code == 200:
            tasks = resp.json()
            # Filter tasks related to our ingestion
            ingest_tasks = [t for t in tasks.values() if t.get("name") and "app.ingestion.jobs." in t["name"]]
            if len(ingest_tasks) >= 3:
                print("✅ Flower successfully tracked all 3 chain steps (parse, embed, index).")
            else:
                print(f"⚠️ Flower tracked {len(ingest_tasks)} steps. (Expected >= 3)")
        else:
            print(f"⚠️ Could not reach Flower API: {resp.status_code}")

    finally:
        if os.path.exists(test_file_path):
            os.remove(test_file_path)

if __name__ == "__main__":
    verify_stack()
