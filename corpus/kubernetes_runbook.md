# Kubernetes Runbook

## Resource Limits
All production pods must have CPU and memory limits set.
Example: CPU request 100m, limit 500m. Memory request 256Mi, limit 512Mi.

## Horizontal Pod Autoscaler (HPA)
Use HPA to scale FastAPI services based on target CPU. MinReplicas: 3, MaxReplicas: 10.
