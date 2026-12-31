# SentinelOps investigation API

The private dashboard serves at `/` from the SentinelOps application container on port `8080`. All five incidents use bundled synthetic evidence. A report may suggest operator checks, and the application only executes the bounded analysis and writes investigation records.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/live` | Process liveness |
| GET | `/health` | HTTP 200 after runbook indexing succeeds and Nemotron serves the configured model, otherwise HTTP 503 |
| GET | `/api/status` | Model name, readiness and AWS region |
| GET | `/api/scenarios` | Five synthetic incident fixtures (`mode=simulation`, default), live read-only AWS sandbox telemetry (`mode=live`, optional `refresh=true`), or both (`mode=all`) |
| POST | `/api/investigations` | HTTP 202 and an investigation ID for a simulation (`{"scenario":"batch"}`) or live AWS (`{"scenario":"live-gpu-ingress"}`) request |
| GET | `/api/investigations/{id}` | The report, with status `running`, `complete` or `failed` |
| GET | `/api/investigations` | Up to 50 reports, newest first. Set `limit` to request fewer |
| GET | `/api/cloud/overview` | Read-only live AWS resource topology, Spot AZ price comparison, hourly/monthly cost breakdown, and cost anomaly signals |
| GET | `/api/cloud/security` | Automated read-only AWS & runtime security/compliance controls plus recent CloudTrail audit events |
| GET | `/api/cloud/logs` | Unified live stream of CloudTrail audit events, namespace-scoped EKS pod logs (`sentinel`, `nemotron`), and Kubernetes events |

Poll the report after submission. Running and failed reports can omit fields reached later in the investigation. Each replica processes up to two durable jobs concurrently. See [queue recovery and history](queue.md). All routes except GET /live require reviewer credentials. An unready dependency returns HTTP 503 for new submissions.

## Runtime configuration

| Variable | Purpose |
| --- | --- |
| `SENTINEL_PASSWORD` | Reviewer secret from Kubernetes, at least 32 characters |
| `AWS_REGION` | AWS region for evidence storage |
| `VECTOR_BUCKET`, `VECTOR_INDEX` | S3 Vectors bucket and cosine index with 384 float32 dimensions |
| `REPORT_BUCKET` | S3 evidence bucket |
| `TABLE` | DynamoDB table with string partition key `id` |
| `MODEL_URL` | Private OpenAI-compatible endpoint, defaults to `http://nemotron:8000/v1` |
| `MODEL_NAME` | Served model alias, defaults to `nemotron` |

At startup the service upserts five runbooks using semantic embeddings from `BAAI/bge-small-en-v1.5`. The image build caches the FastEmbed model for offline runtime inference. Investigations query S3 Vectors with an embedding of the scenario and its observations. Citations contain the ranked runbook excerpts and cosine similarities returned through the query. The application role needs `s3vectors:PutVectors`, `s3vectors:QueryVectors` and `s3vectors:GetVectors` to return citation metadata. [FastEmbed model list](https://qdrant.github.io/fastembed/examples/Supported_Models/) and [S3 Vectors query permissions](https://docs.aws.amazon.com/boto3/latest/reference/services/s3vectors/client/query_vectors.html)

Nemotron requests the metric calculation through a native function call or a structured JSON tool decision. The backend validates the scenario against the request and runs the bundled series through the Wasmtime sandbox. A second inference receives the calculated result and returns a report with references to the supplied evidence and retrieved runbooks. Missing or unknown references fail the investigation. [vLLM tool calling](https://docs.vllm.ai/en/latest/features/tool_calling/)

The backend persists progress and history in DynamoDB using `PutItem`, `GetItem`, `UpdateItem` and indexed `Query`. Successful reports are archived with `PutObject` at `reports/{id}.json` or `reports/{id}/{attempt-token}.json` after recovery in the evidence bucket before DynamoDB publishes the completed state. Each archive includes the source metric series, threshold, observations, runbook citations, analysis and model-selected references.

## Verification

Install `sentinel/requirements.txt` in a Python environment and run `python -m unittest discover -s sentinel -t . -v`. The backend tests exercise all five paths with AWS clients and the inference endpoint mocked. To build the image from the repository root, run `docker build -f sentinel/Dockerfile -t sentinel:local .`.

For a deployed instance, check `/health`, start each scenario, and compare the completed API report with its S3 archive. Verify that every archive includes its raw scenario snapshot and that the selected evidence and runbook IDs resolve within the archived records.
