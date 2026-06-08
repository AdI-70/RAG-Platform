# API Security Standards

## HTTP Headers
All API responses must include:
- X-Frame-Options: DENY
- Content-Security-Policy: default-src 'self'

## Rate Limiting
FastAPI services must implement rate limiting using token bucket middleware.
Default limit: 100 requests per minute per IP.
