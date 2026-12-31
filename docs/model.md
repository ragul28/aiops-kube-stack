# From data to prediction

train.py creates 101 synthetic observations from 0 through 1000 requests per second. Demand starts at two workers and increases by one per 20 requests per second with a repeating noise pattern. Every fifth row is reserved for evaluation. The remaining 80 fit a straight line by least squares.

The quality gate compares rounded predictions against the 21 held-out targets. An average absolute error of 2 workers or more stops the build. This checks the example relationship only. To assess real capacity, collect traffic and latency measurements, define the service target and evaluate on later traffic before using any estimates.

The server loads model.json once at startup. The ID fingerprints coefficients and error, so it can change across Python versions. It does not identify the source revision. Track the image digest separately.

| Request | Result |
| --- | --- |
| GET /health | HTTP 200 and loaded model ID |
| POST /predict | JSON object with only numeric rps in [0, 1000] returns workers and model |
| Invalid JSON, invalid fields or body over 1024 bytes | HTTP 400 |
| Unknown GET or POST route | HTTP 404 |

Use a Content-Length header. The server has no authentication, TLS or rate limits. Keep it on loopback or in an isolated demo cluster. Other pods may reach a ClusterIP service.
