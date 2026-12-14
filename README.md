<div align="center">

# OpsPilot

**Human-in-the-Loop AI Support Triage & Transactional Execution Control Plane**

[![CI/CD](https://img.shields.io/badge/CI%2FCD-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)](./.github/workflows/ci-cd.yml)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL%2016-pgvector%20HNSW%20%2B%20FTS-336791?logo=postgresql&logoColor=white)](./apps/api/alembic/versions/0001_initial_schema.py)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async%20Control%20Plane-009688?logo=fastapi&logoColor=white)](./apps/api/opspilot_api/main.py)
[![LangGraph](https://img.shields.io/badge/LangGraph-4--Node%20Triage%20DAG-1C3C3C)](./apps/worker/opspilot_worker/graph.py)
[![Kubernetes](https://img.shields.io/badge/Kubernetes-Kustomize%20%2B%20EKS%20IRSA-326CE5?logo=kubernetes&logoColor=white)](./infra/k8s/base/kustomization.yaml)

</div>

---

## Problem Statement

Autonomous support agents fail in production for two predictable reasons: **unbounded side effects** (an LLM hallucinating a refund or issuing duplicate mutations on queue retries) and **retrieval drift** (semantic search missing exact order IDs or policy clauses stored out-of-band from transactional state).

**OpsPilot** enforces a strict separation between **AI proposal generation** and **ACID state mutation**:

1. **Asynchronous Triage (`apps/worker`):** A LangGraph pipeline consumes ticket IDs from Amazon SQS, grounds its decision in live PostgreSQL account/order state and Hybrid RAG policy retrieval, and persists a `pending` proposal—never mutating billing or subscription rows.
2. **Transactional Execution (`apps/api`):** Human agents inspect the customer's order history, retrieved policy chunks (with cosine & RRF scores), and proposed payload in a split-screen Next.js console (`apps/web`). Approval acquires pessimistic row-level locks (`SELECT ... FOR UPDATE`) to guarantee exactly-once execution and immutable audit logging.

---

## System Architecture

```mermaid
flowchart LR
    UI["Agent Approval Console<br/>Next.js App Router (apps/web)"]
    API["FastAPI Control Plane<br/>(apps/api)"]
    PG[("PostgreSQL 16 + pgvector<br/>HNSW · GIN FTS · FOR UPDATE · Audit Trigger")]
    SQS["Amazon SQS / LocalStack<br/>opspilot-tickets"]
    DLQ["Dead-Letter Queue<br/>opspilot-tickets-dlq (maxReceiveCount=3)"]
    Worker["Async LangGraph Worker<br/>(apps/worker)"]
    LLM["Gemini API<br/>Structured Outputs + 768-d Embeddings"]

    UI -->|"POST /tickets · GET /tickets/{id}<br/>POST /actions/{id}/approve"| API
    API -->|"1. Persist ticket (queued)<br/>2. Pessimistic lock on approval"| PG
    API -->|"Enqueue ticket_id<br/>(post-commit only)"| SQS
    SQS -->|"Long-poll (20s)"| Worker
    SQS -.->|"Poison-pill redrive"| DLQ
    Worker -->|"Hybrid RRF Search<br/>(Cosine + tsvector)"| PG
    Worker -->|"Embed & Triage"| LLM
    Worker -->|"INSERT pending proposal<br/>(idempotency_key UNIQUE)"| PG
```

---

## Core Engineering Guarantees & Trade-offs

### 1. Single ACID Store for Relational State & Hybrid Vector Search
- **Implementation:** `knowledge_chunks` stores a `vector(768)` column indexed with **HNSW (`vector_cosine_ops`, `m=16`, `ef_construction=64`)** alongside a persisted generated `tsvector` column indexed with **GIN**.
- **Reciprocal Rank Fusion (RRF):** [rag.py](packages/opspilot_common/opspilot_common/rag.py) executes a single SQL CTE combining top-20 semantic candidates (`1 - (embedding <=> :query_vec)`) and top-20 lexical candidates (`ts_rank_cd(content_tsv, websearch_to_tsquery(...))`) via `1 / (60 + rank)`.
- **Trade-off:** Co-locating vectors in PostgreSQL eliminates dual-write synchronization lag with external vector stores (Qdrant/Pinecone) and allows policy updates and lookups inside standard SQL transactions.

### 2. Pessimistic Row-Level Concurrency, Guardrails & Engine-Enforced Auditability
- **Authenticated Agent Identity:** Mutating endpoints (`/tickets`, `/tickets/{id}/retriage`, `/tickets/{id}/resolve`, `/actions/{id}/approve`, `/actions/{id}/reject`, `/knowledge/ingest`) require a Bearer HS256 JWT issued via `POST /auth/token`. `actor_id` is derived cryptographically from the verified token and cannot be spoofed in request payloads.
- **Double-Click / Race Protection:** `POST /actions/{id}/approve` ([actions.py](apps/api/opspilot_api/routers/actions.py)) executes `SELECT ... FROM proposed_actions WHERE id = :id FOR UPDATE` inside a database transaction. Concurrent requests immediately receive `409 Conflict` once the first transaction transitions `approval_status` from `pending` to `executed`.
- **Server-Side Policy Guardrails (Prompt-Injection Defense):** Both the LangGraph worker ([graph.py](apps/worker/opspilot_worker/graph.py)) and approval transaction ([policy.py](packages/opspilot_common/opspilot_common/policy.py)) enforce deterministic checks (7-day delivered window, 10-day late-delivery threshold, exact order amount match, ₹25,000 automated refund cap, non-enterprise trial extension cap). Violating proposals return `422 Unprocessable Entity` and are blocked even if an LLM is tricked by ticket text.
- **Partial Unique Index & Re-triage Safety:** A partial unique index (`uq_proposed_actions_one_pending_per_ticket` on `ticket_id WHERE approval_status = 'pending'`) guarantees at most one pending proposal per ticket even if an SQS redelivery yields a different `action_type`, while per-attempt keys (`{ticket_id}:attempt:{n}`) allow re-triage after rejection.
- **Immutable Audit Trail:** [0001_initial_schema.py](apps/api/alembic/versions/0001_initial_schema.py) and [0002_hardening_outbox_and_guardrails.py](apps/api/alembic/versions/0002_hardening_outbox_and_guardrails.py) attach `BEFORE UPDATE OR DELETE` and `BEFORE TRUNCATE` triggers on `audit_logs`. In production, pair this with a non-owner runtime DB role lacking `TRUNCATE`/`TRIGGER` privileges (and ship logs to CloudWatch/S3 Object Lock if WORM compliance is required).

### 3. Transactional Outbox, Rejection Semantics & Poison-Pill Isolation
- **Atomic Outbox Relay:** `POST /tickets` and `POST /tickets/{id}/retriage` write the `Ticket` state and an `OutboxEvent` inside the *same* database transaction, then perform a best-effort SQS publish. If the API crashes mid-publish or SQS is momentarily unreachable, the worker's outbox relay ([main.py](apps/worker/opspilot_worker/main.py)) claims unpublished rows via `SELECT ... FOR UPDATE SKIP LOCKED` and dispatches them with exponential backoff.
- **Rejection Lifecycle (`needs_manual_review`):** Rejecting a proposal moves the ticket to `needs_manual_review` rather than silently marking it `resolved`, keeping the request visibly open for manual resolution (`POST /tickets/{id}/resolve`) or fresh triage (`POST /tickets/{id}/retriage`).
- **DLQ Isolation:** Unrecoverable worker errors are left unacknowledged so SQS visibility timeout expires and redrives poison-pill messages to `opspilot-tickets-dlq` after `maxReceiveCount = 3`.

### 4. Cloud-Native Kubernetes & Zero-Key AWS Identity (IRSA)
- **Container Hardening:** Multi-stage Dockerfiles build minimal runtime images for `api`, `worker`, and `web` executing as non-root users with `allowPrivilegeEscalation: false` and dropped Linux capabilities.
- **IRSA Authentication:** EKS pods assume an IAM role via OIDC federation ([iam_irsa.tf](infra/aws/terraform/iam_irsa.tf)) scoped to `system:serviceaccount:opspilot:opspilot-sa`, granting least-privilege access to SQS and AWS Secrets Manager with zero static IAM keys.
- **Autoscaling:** `opspilot-api` scales on CPU utilization via Kubernetes `HPA` ([hpa.yaml](infra/k8s/base/hpa.yaml)), with a KEDA `ScaledObject` ([keda-worker-scaledobject.yaml](infra/k8s/base/keda-worker-scaledobject.yaml)) targeting SQS queue depth for `opspilot-worker`.

---

## Repository Structure

```text
├── packages/opspilot_common/   # Shared SQLAlchemy 2.0 ORM, Hybrid RRF RAG, SQS client, Gemini/Mock AI
├── apps/
│   ├── api/                    # FastAPI control plane, Alembic migrations, seeder, pytest suite
│   ├── worker/                 # Async SQS consumer + 4-node LangGraph triage state machine
│   └── web/                    # Next.js App Router split-screen approval & audit console
├── data/policies/              # Markdown policy corpus embedded into pgvector
├── infra/
│   ├── localstack/             # LocalStack SQS + DLQ bootstrap
│   ├── k8s/                    # Kustomize base + kind-local & aws-prod overlays
│   └── aws/                    # Terraform (RDS, SQS, ECR, IRSA), eksctl cluster, IAM policies
└── .github/workflows/ci-cd.yml # Migrations, pytest, Next.js build, Kustomize, ECR/EKS rollout
```

---

## Verification & Deployment Reference

| Layer | Command / Mechanism | What It Proves |
|---|---|---|
| **Local Full Stack** | `cp .env.example .env && docker compose up --build` | PostgreSQL 16 + `pgvector`, LocalStack SQS+DLQ, Alembic migration + seed, API (`:8000`), Worker, Web (`:3000`) |
| **Schema & Concurrency Tests** | `TEST_DATABASE_URL=... pytest apps/api/tests -v` | Concurrent `FOR UPDATE` approval race (`200` + `409`s), immutable `audit_logs` trigger, Hybrid RRF SQL, LangGraph DAG |
| **Frontend Quality Gate** | `cd apps/web && npm run typecheck && npm run lint && npm run build` | Strict TypeScript, Next.js ESLint rules, standalone production bundle |
| **Kubernetes Manifests** | `kubectl kustomize infra/k8s/overlays/{kind-local,aws-prod}` | Validated Deployment, Service, HPA, ConfigMap, IRSA ServiceAccount, and Ingress specs |
| **AWS Infrastructure** | `eksctl create cluster -f infra/aws/eksctl/cluster.yaml` + `terraform apply` | Private `db.t4g.micro` RDS, encrypted SQS + DLQ, ECR repos, Secrets Manager, and OIDC IRSA role |

> **Offline Evaluation Mode:** If `GEMINI_API_KEY` is omitted, `opspilot_common.ai.get_ai_client` falls back to `MockAIClient` using deterministic L2-normalized 768-d feature hashing so pgvector HNSW/RRF queries and the full LangGraph pipeline execute end-to-end without external credentials.
