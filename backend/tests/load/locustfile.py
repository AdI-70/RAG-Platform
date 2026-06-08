import json
import random
from locust import HttpUser, task, between

# Sample queries from our eval dataset
SAMPLE_QUERIES = [
    "How do I add a dependency injection parameter to a FastAPI route?",
    "What is the difference between async def and def in FastAPI?",
    "How do I configure CORS in FastAPI?",
    "What HTTP status code should an API return when a resource is not found?",
    "How do I implement OAuth2 password flow with JWT?",
    "What is the P0 incident classification response time?",
    "How do I run a Docker container as a non-root user?",
    "What monitoring alerts should be configured for PostgreSQL?",
    "What is the data retention policy for user query logs?",
    "How do I set up a Horizontal Pod Autoscaler in Kubernetes?"
]

class RAGUser(HttpUser):
    # Simulate users reading responses before asking another question
    wait_time = between(5, 15)

    def on_start(self):
        """
        On start, the user logs in to get an access token.
        For this load test, we assume a mock auth endpoint or token generation is available.
        If using actual auth, you'd call the /token endpoint here.
        We'll just set a mock header or use a pre-provisioned token.
        """
        self.headers = {
            "Content-Type": "application/json",
            # "Authorization": "Bearer <your-test-token>"
        }

    @task(3)
    def cached_query(self):
        """Simulate users asking the most common queries (high cache hit rate)."""
        query = "How do I configure CORS in FastAPI?"
        self._send_query(query)

    @task(1)
    def random_query(self):
        """Simulate users asking varied queries from the corpus (low cache hit rate)."""
        query = random.choice(SAMPLE_QUERIES)
        self._send_query(query)

    def _send_query(self, query: str):
        payload = {
            "query": query,
            "top_k": 5,
            "use_pro_model": False,
            "debug": False
        }
        
        with self.client.post(
            "/api/v1/query",
            json=payload,
            headers=self.headers,
            catch_response=True,
            timeout=10.0 # SLA is 4s, hard timeout 10s
        ) as response:
            if response.status_code == 200:
                data = response.json()
                if "answer" not in data:
                    response.failure("Response missing 'answer' field")
                elif data.get("latency_ms", 0) > 4000:
                    # We can mark it as success but log a warning, or fail it if strictly enforcing SLA
                    response.success() 
                else:
                    response.success()
            else:
                response.failure(f"Failed with status {response.status_code}: {response.text}")

# Instructions to run:
# pip install locust
# locust -f tests/load/locustfile.py --host=http://localhost:8000
