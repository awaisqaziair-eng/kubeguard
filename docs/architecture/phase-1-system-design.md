# KubeGuard Phase 1 — System Architecture and Engineering Design

| Field | Value |
|---|---|
| Project | KubeGuard — Autonomous Kubernetes Penetration Testing Framework |
| Document status | Proposed — implementation approval required |
| Phase | 1 (design only) |
| Architecture style | Modular monolith control plane + isolated execution workers |
| Primary deployment | Docker for local development; Kubernetes for integration and production-like environments |
| Safety posture | Deny by default; passive assessment by default; explicit authorization for every active action |

## 0. Executive decision

KubeGuard will be built as a **policy-governed security assessment platform**, not as an unrestricted exploitation launcher. “Autonomous” means that, after a user defines an authorized target, scope, time window, tool profile, and safety mode, KubeGuard can schedule, execute, normalize, correlate, and report the approved checks without manual coordination. It never means autonomous scope expansion.

The first implementation should be a **modular monolith** for the API and domain logic, plus a separately deployable worker. This provides clean boundaries without the operational burden of premature microservices. Tool execution is always outside the API process and uses short-lived, isolated Kubernetes Jobs or hardened subprocess runners in development.

### Why this architecture

- Security tools are untrusted, resource-intensive third-party executables. Isolating them protects the API and database.
- Assessments are long-running and must survive API restarts, so request handlers cannot own their lifecycle.
- A normalized finding model prevents the UI and reporting layers from becoming coupled to vendor-specific JSON.
- Explicit engagement authorization, policy evaluation, and audit logging are first-class domain concepts.
- A modular monolith keeps Phase 2–6 achievable for an FYP while preserving clear extraction points for future services.

### Fit within the overall system

- The **control plane** owns identity, authorization, target metadata, engagement scope, orchestration state, findings, and reports.
- The **execution plane** owns tool lifecycle and receives only the minimum scoped credentials and parameters needed for one run.
- The **data plane** stores transactional metadata in PostgreSQL and report/raw-output artifacts behind a storage abstraction.
- The **presentation plane** is a React application that consumes a versioned FastAPI contract.

### Dependencies

Core runtime dependencies are Python 3.12+, FastAPI, Pydantic, SQLAlchemy, psycopg2, PostgreSQL, the Kubernetes Python client, asyncio, subprocess, requests, Jinja2, and ReportLab. Recommended supporting dependencies are Alembic for schema migrations and `pydantic-settings` for typed configuration. The frontend should use React with TypeScript, Vite, Tailwind CSS, React Router, and a query/cache library such as TanStack Query.

No message broker is required initially. PostgreSQL will provide a durable work queue using leases and `SELECT ... FOR UPDATE SKIP LOCKED`. The queue is hidden behind a port so Redis, RabbitMQ, or a managed queue can replace it later.

### Security considerations

- Every assessment requires an approved, unexpired engagement whose target and namespace/CIDR scope contains the requested operation.
- Passive checks are the default. State-changing kube-hunter checks require a controlled-active approval. Peirates is restricted to disposable lab targets.
- Kubeconfig files, bearer tokens, private keys, and passwords are not stored as normal database fields.
- Scanner containers run non-root, with dropped Linux capabilities, read-only root filesystems, resource limits, timeouts, and deny-by-default network rules where tool behavior permits.
- Commands are built as argument arrays and executed without a shell.
- Tool output is treated as untrusted input before parsing, logging, displaying, or inserting into reports.

### Scalability considerations

- The API is stateless and can scale horizontally.
- Workers claim assessment/tool-run leases and can scale independently.
- Each tool run is an idempotent unit with bounded retries and a stable fingerprint.
- Raw outputs and generated reports use an artifact-store interface: local/PVC storage in development and S3-compatible storage later.
- Workspace IDs are present in all tenant-owned aggregate roots, enabling future row-level isolation.

## 1. Scope, assumptions, and non-goals

### Phase 1 deliverables

This document completes:

1. High-level system architecture
2. Component and trust-boundary diagrams
3. Backend architecture
4. Frontend architecture
5. Database design
6. REST API design
7. Enterprise folder structure
8. Configuration strategy
9. Logging and audit strategy
10. Security strategy
11. Development roadmap

### Assumptions

- Initial users are security engineers, project evaluators, and cluster owners.
- Kind or Minikube is the approved development target.
- Production-like deployments separate the KubeGuard management cluster from assessed clusters.
- One assessment may run several tools, but the active-tool concurrency is policy-limited.
- PostgreSQL is the source of truth for workflow state.
- AI assists remediation text only; it does not decide scope, grant authorization, or execute attacks.

### Non-goals for Phase 1

- No scanner invocation, parser, Kubernetes manifest, database migration, API handler, or UI code.
- No unbounded internet or CIDR discovery.
- No credential harvesting or secret extraction.
- No production execution of Peirates.
- No automatic remediation changes to assessed clusters.
- No training or fine-tuning of an AI model.

## 2. Quality attributes and design principles

| Attribute | Architectural response |
|---|---|
| Safety | Engagement scope, execution-mode policy, approvals, preflight checks, kill switch, immutable audit events |
| Security | OIDC-ready authentication, workspace RBAC, short-lived target credentials, encryption, hardened jobs |
| Reliability | Durable workflow state, leases, idempotency, bounded retries, timeouts, cancellation, partial-success state |
| Maintainability | Clean Architecture dependency rule, feature modules, typed ports, adapters, migrations, contract tests |
| Extensibility | Tool adapter/parser contracts, provider-neutral AI and artifact ports, canonical finding schema |
| Scalability | Stateless API, horizontally scalable workers, PostgreSQL queue initially, artifact storage abstraction |
| Observability | Structured JSON logs, request/assessment/tool correlation IDs, metrics-ready event model, audit trail |
| Testability | Pure domain policies, fake ports, golden parser fixtures, API contracts, disposable Kind test cluster |
| Privacy | Data classification, output redaction, scoped report access, retention and deletion policies |

### SOLID and patterns

- **Single Responsibility:** scheduling, policy evaluation, tool invocation, parsing, correlation, and reporting are separate services.
- **Open/Closed:** a new tool is added through adapters and parsers, not changes to API or domain entities.
- **Liskov Substitution:** all tool adapters obey the same lifecycle and result contract.
- **Interface Segregation:** focused ports exist for repositories, secrets, artifacts, tools, identity, and remediation.
- **Dependency Inversion:** use cases depend on ports; infrastructure implements them.
- **Patterns:** Strategy (tools/scoring), Adapter (third-party tools), Repository + Unit of Work (persistence), Factory (tool selection), State Machine (assessment lifecycle), Policy Object (authorization/scope), Outbox (reliable events), and Circuit Breaker/Retry (external services).

## 3. High-level system architecture

```mermaid
flowchart LR
    User[Security engineer / cluster owner]
    Browser[React + TypeScript SPA]

    subgraph CP[Trust boundary A — KubeGuard control plane]
        API[FastAPI REST API]
        Policy[Authorization and scope policy]
        Orchestrator[Assessment orchestrator]
        Normalize[Finding normalization and correlation]
        Report[HTML / PDF report service]
        AI[AI remediation port\noptional and human-reviewed]
        DB[(PostgreSQL)]
        Artifacts[(Artifact store\nPVC initially)]
        Audit[(Append-only audit events)]
    end

    subgraph EP[Trust boundary B — isolated execution plane]
        Worker[Execution worker / reconciler]
        Jobs[Ephemeral hardened tool Jobs]
        Tools[Kubescape · Trivy · Kubeaudit*\nkube-hunter* · Peirates**]
    end

    subgraph TP[Trust boundary C — authorized target]
        K8s[Kubernetes API and approved endpoints]
        Scope[Approved namespaces / resources / CIDRs]
    end

    User -->|HTTPS| Browser
    Browser -->|/api/v1 + OIDC token| API
    API --> Policy
    API --> Orchestrator
    API --> DB
    Orchestrator --> DB
    Worker -->|leases queued work| DB
    Worker --> Jobs
    Jobs --> Tools
    Tools -->|minimum scoped access| K8s
    Policy -. constrains .-> Scope
    Worker -->|raw artifact + checksum| Artifacts
    Worker --> Normalize
    Normalize --> DB
    Report --> DB
    Report --> Artifacts
    Report -. sanitized context only .-> AI
    API --> Audit
    Worker --> Audit

    classDef warning stroke-width:2px,stroke-dasharray: 5 5;
    class Tools warning;
```

`*` kube-hunter and Kubeaudit are legacy-risk integrations: kube-hunter states it is no longer under active development, while Kubeaudit was archived in October 2024. Their adapters must therefore be disabled by default outside compatibility demonstrations and must never be treated as the primary coverage source.

`**` Peirates is lab-intrusive only and requires a disposable lab target, named approval, and a second confirmation immediately before execution.

### Recommended deployment topology

```mermaid
flowchart TB
    Internet[Operator browser]

    subgraph MGMT[Management Kubernetes cluster]
        Ingress[Ingress / TLS termination]
        Frontend[Frontend deployment]
        API2[API deployment\n2+ replicas when HA is required]
        Worker2[Worker deployment\nN replicas]
        RunnerNS[Dedicated kubeguard-runners namespace]
        ToolJob[One hardened Job per tool run]
        PG[(PostgreSQL\nexternal or StatefulSet for development)]
        PV[(Artifact PVC\nobject storage later)]
    end

    subgraph TARGET[Authorized target cluster]
        TargetAPI[Kubernetes API]
        TargetSA[Scoped assessment identity]
        TargetNS[Approved namespaces]
    end

    subgraph LAB[Disposable lab cluster only]
        PeiratesJob[Peirates interactive/controlled runner]
    end

    Internet -->|TLS| Ingress
    Ingress --> Frontend
    Ingress --> API2
    API2 --> PG
    Worker2 --> PG
    Worker2 --> ToolJob
    ToolJob --> PV
    ToolJob -->|short-lived token + allowlisted endpoint| TargetAPI
    TargetSA -. authorization .-> TargetNS
    Worker2 -. lab authorization only .-> PeiratesJob
```

For a single Kind/Minikube environment, management and target workloads may share a cluster but must use separate namespaces, ServiceAccounts, RBAC, quotas, and NetworkPolicies. This is a development concession, not the recommended production trust model.

## 4. Component model and responsibilities

| Component | Responsibility | Must not do |
|---|---|---|
| Web UI | Workspaces, targets, engagement approvals, assessment status, finding triage, report access | Enforce security authorization by itself |
| FastAPI interface | Validate HTTP input, authenticate, invoke use cases, return versioned resources/problems | Run scanner commands or contain business rules |
| Identity/RBAC | Map OIDC subject to workspace role and action permissions | Store plaintext passwords in the initial production design |
| Engagement policy | Validate ownership, scope, execution mode, approval, and time window | Be bypassed by workers or internal APIs |
| Assessment orchestrator | Create tool-run plan, persist transitions, cancel/retry safely | Parse vendor output |
| Queue/lease adapter | Durable claims, heartbeats, retry visibility, dead-letter state | Hide failures or retry active tests automatically |
| Execution worker | Preflight, launch, observe, timeout, cancel, and collect artifacts | Accept raw user command strings |
| Tool adapter | Convert a validated tool request into a safe execution specification | Make authorization decisions |
| Tool parser | Validate vendor result and map it to canonical observations | Trust unknown fields or HTML |
| Correlation engine | Fingerprint, deduplicate, merge evidence, normalize severity | Invent evidence or silently discard conflicts |
| Report service | Render deterministic HTML/PDF and optional AI-assisted remediation | Publish unsanitized raw output |
| AI remediation adapter | Draft remediation from redacted, bounded finding context | Trigger tools, receive credentials, or mark findings fixed |
| PostgreSQL | Transactional state, normalized findings, audit records, queue leases | Store large PDFs/raw outputs or target secrets directly |
| Artifact store | Raw output and report blobs with checksum and retention metadata | Be anonymously accessible |

### Assessment lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued: approved request + idempotency check
    queued --> preflight: worker lease acquired
    preflight --> running: policy, target, capability, and scope checks pass
    preflight --> failed: validation or connectivity failure
    running --> aggregating: all tool runs terminal
    running --> cancel_requested: authorized cancel
    cancel_requested --> cancelled: jobs terminated and artifacts finalized
    aggregating --> reporting: normalized findings committed
    reporting --> succeeded: all required runs and report succeed
    reporting --> partial: optional run failed / report degraded
    running --> failed: required run fails
    queued --> cancelled: cancelled before execution
```

Terminal states are `succeeded`, `partial`, `failed`, and `cancelled`. A worker may resume only non-terminal work whose lease has expired. Active or intrusive tool runs are never automatically retried without policy re-evaluation.

## 5. Security-tool integration policy

| Tool | Intended coverage | Default mode | Execution risk | Phase-in decision |
|---|---|---|---|---|
| Kubescape | Cluster/workload misconfiguration and framework checks | Safe passive | Low–medium; reports may contain sensitive metadata | Primary adapter |
| Trivy | Kubernetes, image, vulnerability, secret/misconfiguration scanning as configured | Safe passive | Medium; database downloads, registry access, possible node collector | Primary adapter |
| Kubeaudit | Workload security configuration compatibility checks | Disabled compatibility mode | Project archived; stale checks/image availability | Optional legacy adapter |
| kube-hunter | Attacker-view discovery and weakness testing | Passive only | Network probing; active mode can change state | Optional legacy adapter; active requires controlled-active approval |
| Peirates | Privilege escalation and pivot simulation | Disabled | Intrusive, state-changing, may access secrets/tokens | Disposable lab only; isolated milestone |

Every adapter declares:

- supported execution modes;
- required Kubernetes API verbs and network destinations;
- required/optional input fields;
- output format and parser version;
- image digest and tool version;
- default timeout, CPU/memory limits, and maximum output size;
- whether retry is safe;
- sensitivity of produced evidence;
- cleanup behavior and health/preflight checks.

## 6. Backend architecture

### Dependency rule

```mermaid
flowchart LR
    HTTP[Inbound adapters\nFastAPI routes, schemas, middleware]
    APP[Application layer\nuse cases, DTOs, ports]
    DOMAIN[Domain layer\nentities, value objects, policies]
    OUT[Outbound adapters\nSQLAlchemy, tools, Kubernetes, artifacts, OIDC, AI]
    INFRA[Infrastructure\nconfig, DB engine, logging, queue, bootstrap]

    HTTP --> APP
    APP --> DOMAIN
    OUT --> APP
    INFRA --> HTTP
    INFRA --> OUT
```

Dependencies point inward. The domain imports neither FastAPI, SQLAlchemy, Kubernetes, nor scanner packages.

### Domain modules

| Module | Primary concepts |
|---|---|
| Identity | User, Workspace, Membership, Role, Permission |
| Targets | TargetCluster, CredentialReference, ConnectionPolicy |
| Engagements | Engagement, Scope, Approval, ExecutionMode, AuthorizationPolicy |
| Assessments | Assessment, ToolRun, state transitions, cancellation and retry policy |
| Findings | Finding, Evidence, Severity, Confidence, Fingerprint, TriageStatus |
| Reporting | Report, ReportFormat, remediation provenance |
| Auditing | AuditEvent, Actor, action, subject, outcome |

### Application use cases

- Register, validate, disable, and list targets.
- Create, submit, approve, revoke, and expire engagements.
- Create/cancel/get/list assessments.
- Lease/reconcile tool runs.
- Ingest and normalize tool results.
- Triage findings and record risk acceptance.
- Generate and retrieve reports.
- Query audit activity.

Use cases coordinate domain objects and ports under a Unit of Work. HTTP details, SQL rows, scanner JSON, and Kubernetes Job objects do not cross into the domain.

### Key ports

- `WorkspaceRepository`, `TargetRepository`, `EngagementRepository`, `AssessmentRepository`, `FindingRepository`, `ReportRepository`, `AuditRepository`
- `UnitOfWork`
- `WorkQueue`
- `ToolRunner` and `ToolResultParser`
- `KubernetesGateway`
- `SecretProvider`
- `ArtifactStore`
- `IdentityProvider`
- `RemediationProvider`
- `Clock` and `IdGenerator`

### Worker model

1. Claim a queued tool run using a time-limited database lease.
2. Re-load the current engagement and re-evaluate authorization.
3. Resolve a secret reference just-in-time.
4. Perform a safe target identity/capability preflight.
5. Create a hardened tool execution specification.
6. Launch and monitor the job with heartbeat, timeout, and cancellation.
7. Store bounded raw output as an artifact and record its SHA-256 digest.
8. Parse in a separate, failure-contained step.
9. Commit normalized findings and an outbox event atomically.
10. Revoke/delete temporary credentials and execution resources.

## 7. Frontend architecture

React should be implemented with TypeScript. TypeScript is a deliberate production-quality addition: it reduces API-contract drift and makes role, state, severity, and form models explicit.

```mermaid
flowchart TB
    App[Application shell\nrouter, providers, error boundary]
    Auth[Auth and session]
    Features[Feature modules]
    Shared[Shared UI primitives]
    APIClient[Generated/typed API client]
    Query[Server-state query cache]
    Forms[Form and schema validation]

    App --> Auth
    App --> Features
    Features --> Shared
    Features --> Query
    Features --> Forms
    Query --> APIClient
```

### Feature boundaries

- `dashboard`: posture summaries and recent assessments.
- `targets`: target registration, safe connectivity validation, status.
- `engagements`: scope builder, approval state, execution-mode warnings.
- `assessments`: launch form, progress timeline, cancellation.
- `findings`: filtering, evidence, deduplication context, triage.
- `reports`: generation state, HTML/PDF download, provenance.
- `audit`: privileged activity timeline.
- `admin`: workspace membership and policies.

### Frontend rules

- Server state is handled by a query/cache layer; transient UI state remains local.
- URL query parameters hold shareable filters and pagination cursors.
- Forms validate client-side for usability and server-side for authority.
- Route guards improve UX only; the backend remains authoritative.
- No access token is stored in `localStorage`; prefer secure, same-site, HTTP-only cookies through an OIDC/BFF-compatible flow, or short-lived in-memory tokens where required.
- Findings and tool output are rendered as text, never unsanitized HTML.
- Accessibility targets WCAG 2.1 AA: keyboard operation, focus states, semantic tables/forms, and non-color severity cues.
- API errors use RFC 9457 Problem Details and a common error boundary/toast policy.

### Planned routes

| Route | Purpose | Minimum role |
|---|---|---|
| `/dashboard` | Workspace overview | Viewer |
| `/targets` | Target inventory | Viewer |
| `/targets/:id` | Target detail and connection status | Viewer |
| `/engagements` | Authorization records | Viewer |
| `/engagements/:id` | Scope and approval workflow | Viewer; Approver for approval actions |
| `/assessments` | Assessment history | Viewer |
| `/assessments/new` | Launch an assessment | Operator |
| `/assessments/:id` | Live/terminal status and tool runs | Viewer |
| `/findings` | Search and triage findings | Viewer; Analyst to triage |
| `/reports/:id` | Report metadata and download | Viewer with report permission |
| `/audit` | Security audit trail | Auditor |
| `/admin/members` | Workspace membership | Admin |

## 8. Database design

### Entity relationship model

```mermaid
erDiagram
    USERS ||--o{ WORKSPACE_MEMBERSHIPS : has
    WORKSPACES ||--o{ WORKSPACE_MEMBERSHIPS : contains
    WORKSPACES ||--o{ TARGET_CLUSTERS : owns
    WORKSPACES ||--o{ ENGAGEMENTS : authorizes
    TARGET_CLUSTERS ||--o{ ENGAGEMENTS : scopes
    ENGAGEMENTS ||--o{ ENGAGEMENT_APPROVALS : records
    WORKSPACES ||--o{ SCAN_PROFILES : defines
    SCAN_PROFILES ||--o{ SCAN_PROFILE_TOOLS : contains
    ENGAGEMENTS ||--o{ ASSESSMENTS : permits
    SCAN_PROFILES ||--o{ ASSESSMENTS : configures
    ASSESSMENTS ||--o{ TOOL_RUNS : executes
    ASSESSMENTS ||--o{ FINDINGS : produces
    TOOL_RUNS ||--o{ FINDINGS : originates
    FINDINGS ||--o{ FINDING_EVIDENCE : supports
    ASSESSMENTS ||--o{ REPORTS : renders
    WORKSPACES ||--o{ AUDIT_EVENTS : records
    ASSESSMENTS ||--o{ OUTBOX_EVENTS : emits
```

### Core tables

| Table | Important fields and constraints |
|---|---|
| `users` | UUID PK, immutable `issuer` + `subject` unique pair, display metadata, status, timestamps |
| `workspaces` | UUID PK, unique slug, name, policy JSONB, timestamps |
| `workspace_memberships` | workspace/user FK, constrained role, unique pair, created_by |
| `target_clusters` | workspace FK, name, environment, lab flag, API endpoint encrypted/redacted, CA fingerprint, external `credential_ref`, status; unique name per workspace |
| `engagements` | workspace/target FK, mode, status, scope JSONB, start/end time, terms hash, created_by; end > start |
| `engagement_approvals` | engagement FK, decision, approver, reason, policy snapshot/hash, timestamp; append-only |
| `scan_profiles` | workspace FK nullable for built-in profiles, name/version, safety mode, timeout/concurrency policy |
| `scan_profile_tools` | profile FK, tool name, adapter version, enabled, sanitized config JSONB, execution order |
| `assessments` | engagement/profile FK, status, request fingerprint, idempotency key hash, requested_by, timestamps, summary counts, row version |
| `tool_runs` | assessment FK, tool, adapter/tool/image versions, status, attempt, lease owner/expiry, timeout, exit code, artifact ref/digest, timestamps |
| `findings` | assessment/tool-run FK, canonical fingerprint, tool finding ID, category, title, severity, confidence, resource identity JSONB, description, remediation, status, provenance; unique fingerprint per assessment |
| `finding_evidence` | finding FK, kind, redacted content JSONB or artifact slice reference, digest, sensitivity |
| `reports` | assessment FK, format, status, artifact ref/digest, generator version, AI provenance JSONB, timestamps |
| `audit_events` | workspace FK, event UUID, occurred_at, actor, action, subject, outcome, request/assessment correlation, source IP hash, metadata JSONB, previous/event hash |
| `outbox_events` | aggregate type/ID, event type, payload JSONB, created/published timestamp, attempts |
| `idempotency_records` | workspace/key hash, operation, request hash, response resource ID, expiry; unique workspace/key/operation |

### Database conventions

- UUIDs prevent guessable sequential resource IDs.
- All timestamps are `TIMESTAMPTZ` and stored in UTC.
- Statuses are constrained strings/check constraints rather than PostgreSQL enums to reduce migration friction.
- `JSONB` is used for variable scope, resource identity, policy snapshots, and tool metadata—not as a replacement for core relational columns.
- Optimistic row versions prevent lost lifecycle updates.
- Every tenant query includes `workspace_id`; repositories enforce this boundary. PostgreSQL Row-Level Security is a later defense-in-depth option after connection-pool identity semantics are designed and tested.
- Partial indexes cover active leases, queued runs, open findings, and recent audit events.
- Findings are immutable in technical evidence; triage state and analyst annotations change through separately audited actions.
- Alembic owns forward migrations. Production rollback is normally a forward-fix plus database restore plan, not destructive down-migrations.
- PDFs and raw scanner output are stored in the artifact store, not PostgreSQL.

### Data classification and retention

| Class | Examples | Handling |
|---|---|---|
| Public | Product version, public documentation links | Standard integrity controls |
| Internal | Scan profile names, aggregate counts | Authenticated workspace access |
| Confidential | Findings, resource names, topology, reports, raw output | Encryption, least privilege, redaction, retention policy |
| Secret | Kubeconfigs, tokens, private keys, registry passwords | External secret store/Kubernetes Secret reference; never returned by API or logged |

Default proposal: retain normalized findings/audit events for 365 days, reports for 90 days, and raw output for 30 days. These values are configurable policy defaults, not hard-coded behavior.

## 9. REST API design

### Contract standards

- Base path: `/api/v1`.
- JSON request/response bodies; ISO 8601 UTC timestamps; UUID identifiers.
- Direct resource responses for success; RFC 9457 `application/problem+json` for errors.
- Cursor pagination: `?limit=50&cursor=...`; default 50, maximum 200.
- Filtering is allowlisted, e.g. `severity`, `status`, `tool`, `target_id`; sorting is allowlisted.
- `Idempotency-Key` is required for assessment creation and report generation.
- `ETag`/`If-Match` protects mutable approval/profile/triage operations where lost updates matter.
- Long operations return `202 Accepted` with `Location` pointing to the resource.
- `X-Request-ID` is accepted if valid or generated by the API and returned to the client.
- OpenAPI is generated by FastAPI and treated as a tested contract. Internal worker endpoints are not exposed publicly.

### Endpoint catalogue

| Method and path | Purpose | Typical result |
|---|---|---|
| `GET /health/live` | Process liveness only | `200` |
| `GET /health/ready` | DB and required dependency readiness | `200`/`503` |
| `GET /version` | Build/version metadata | `200` |
| `GET /me` | Current identity, workspaces, permissions | `200` |
| `GET/POST /workspaces` | List/create workspaces | `200`/`201` |
| `GET/PATCH /workspaces/{id}` | Workspace metadata/policy | `200` |
| `GET/POST /workspaces/{id}/members` | Membership management | `200`/`201` |
| `DELETE /workspaces/{id}/members/{user_id}` | Remove membership | `204` |
| `GET/POST /targets` | List/register target metadata | `200`/`201` |
| `GET/PATCH/DELETE /targets/{id}` | View/update/soft-disable target | `200`/`204` |
| `POST /targets/{id}/connection-tests` | Safe, non-scanning validation | `202` |
| `GET/POST /engagements` | List/create authorization scope | `200`/`201` |
| `GET/PATCH /engagements/{id}` | View/edit draft engagement | `200` |
| `POST /engagements/{id}/submission` | Submit for approval | `202` |
| `POST /engagements/{id}/approvals` | Approve/reject with reason | `201` |
| `POST /engagements/{id}/revocation` | Revoke authorization | `202` |
| `GET/POST /scan-profiles` | List/create profiles | `200`/`201` |
| `GET/PATCH /scan-profiles/{id}` | View/update profile | `200` |
| `GET/POST /assessments` | List/create async assessment | `200`/`202` |
| `GET /assessments/{id}` | Status, summary, links | `200` |
| `POST /assessments/{id}/cancellation` | Request cancellation | `202` |
| `GET /assessments/{id}/tool-runs` | Tool-run status | `200` |
| `GET /findings` | Paginated, filtered finding list | `200` |
| `GET /findings/{id}` | Finding, evidence metadata, provenance | `200` |
| `PATCH /findings/{id}/triage` | Triage state and reason | `200` |
| `POST /assessments/{id}/reports` | Generate HTML or PDF | `202` |
| `GET /reports/{id}` | Report metadata/status | `200` |
| `GET /reports/{id}/content` | Authorized download/stream | `200` |
| `GET /audit-events` | Privileged, paginated audit query | `200` |

`DELETE` on targets and similar records means soft disable when historical assessments depend on them. Assessment and audit deletion occurs only through an explicit retention workflow.

### Canonical status and severity values

- Engagement: `draft`, `pending_approval`, `approved`, `rejected`, `revoked`, `expired`.
- Assessment: `queued`, `preflight`, `running`, `aggregating`, `reporting`, `succeeded`, `partial`, `failed`, `cancel_requested`, `cancelled`.
- Tool run: `pending`, `leased`, `running`, `succeeded`, `failed`, `timed_out`, `cancelled`, `skipped`.
- Finding severity: `unknown`, `informational`, `low`, `medium`, `high`, `critical`.
- Finding triage: `open`, `investigating`, `accepted_risk`, `false_positive`, `remediated`.

### Authorization roles

| Role | Main permissions |
|---|---|
| Viewer | Read targets, assessments, findings, and permitted reports |
| Analyst | Viewer + triage findings and annotate reports |
| Operator | Analyst + create targets, engagements, profiles, and safe/approved assessments |
| Approver | Review/approve/revoke engagements; cannot approve own controlled-active request by default |
| Auditor | Read audit trail and authorization evidence |
| Admin | Membership and workspace policy administration |

Permissions are checked per action and resource; role names are convenient bundles, not hard-coded route logic.

## 10. Enterprise folder structure

The following is the target hierarchy to scaffold only after Phase 1 approval:

```text
kubeguard/
├── .github/
│   ├── workflows/                 # CI, security, images, release
│   ├── CODEOWNERS
│   └── dependabot.yml
├── backend/
│   ├── src/kubeguard/
│   │   ├── main.py                # FastAPI composition entry point only
│   │   ├── bootstrap.py           # Dependency wiring
│   │   ├── domain/
│   │   │   ├── identity/
│   │   │   ├── targets/
│   │   │   ├── engagements/
│   │   │   ├── assessments/
│   │   │   ├── findings/
│   │   │   ├── reporting/
│   │   │   └── auditing/
│   │   ├── application/
│   │   │   ├── dto/
│   │   │   ├── ports/
│   │   │   │   ├── repositories/
│   │   │   │   ├── tools/
│   │   │   │   ├── artifacts/
│   │   │   │   ├── secrets/
│   │   │   │   ├── identity/
│   │   │   │   └── remediation/
│   │   │   └── use_cases/
│   │   │       ├── targets/
│   │   │       ├── engagements/
│   │   │       ├── assessments/
│   │   │       ├── findings/
│   │   │       └── reports/
│   │   ├── adapters/
│   │   │   ├── inbound/http/
│   │   │   │   ├── v1/routes/
│   │   │   │   ├── schemas/
│   │   │   │   ├── dependencies/
│   │   │   │   ├── middleware/
│   │   │   │   └── exception_handlers/
│   │   │   └── outbound/
│   │   │       ├── persistence/sqlalchemy/
│   │   │       │   ├── models/
│   │   │       │   ├── mappers/
│   │   │       │   └── repositories/
│   │   │       ├── tools/
│   │   │       │   ├── kubescape/
│   │   │       │   ├── trivy/
│   │   │       │   ├── kubeaudit/
│   │   │       │   ├── kube_hunter/
│   │   │       │   └── peirates/
│   │   │       ├── kubernetes/
│   │   │       ├── artifacts/
│   │   │       ├── secrets/
│   │   │       ├── identity/
│   │   │       └── remediation/
│   │   ├── infrastructure/
│   │   │   ├── config/
│   │   │   ├── database/
│   │   │   ├── queue/
│   │   │   ├── logging/
│   │   │   ├── security/
│   │   │   └── telemetry/
│   │   ├── workers/
│   │   │   ├── main.py
│   │   │   ├── dispatcher.py
│   │   │   └── reconciler.py
│   │   └── resources/
│   │       └── report_templates/
│   ├── migrations/
│   │   └── versions/
│   ├── tests/
│   │   ├── unit/
│   │   ├── integration/
│   │   ├── contract/
│   │   └── fixtures/tool_outputs/
│   ├── pyproject.toml
│   ├── alembic.ini
│   └── README.md
├── frontend/
│   ├── src/
│   │   ├── app/                   # Router, providers, layout
│   │   ├── features/
│   │   │   ├── auth/
│   │   │   ├── dashboard/
│   │   │   ├── targets/
│   │   │   ├── engagements/
│   │   │   ├── assessments/
│   │   │   ├── findings/
│   │   │   ├── reports/
│   │   │   ├── audit/
│   │   │   └── admin/
│   │   ├── components/ui/
│   │   ├── api/
│   │   ├── hooks/
│   │   ├── lib/
│   │   ├── types/
│   │   └── styles/
│   ├── tests/
│   ├── package.json
│   ├── tsconfig.json
│   └── vite.config.ts
├── deployment/
│   ├── kubernetes/
│   │   ├── base/
│   │   ├── overlays/
│   │   │   ├── kind/
│   │   │   ├── minikube/
│   │   │   ├── staging/
│   │   │   └── production/
│   │   └── policies/              # RBAC, NetworkPolicy, quotas, PSS
│   └── helm/                      # Reserved; do not duplicate Kustomize initially
├── docker/
│   ├── backend.Dockerfile
│   ├── frontend.Dockerfile
│   ├── worker.Dockerfile
│   └── compose.yaml
├── docs/
│   ├── architecture/
│   ├── adr/
│   ├── api/
│   ├── security/
│   │   ├── threat-model.md
│   │   ├── authorization-model.md
│   │   └── responsible-use.md
│   ├── operations/
│   └── development/
├── reports/                        # Local generated artifacts; gitignored
├── tests/
│   ├── e2e/
│   ├── security/
│   └── lab/
├── scripts/
├── .env.example
├── .gitignore
├── .pre-commit-config.yaml
├── Makefile
├── LICENSE
├── SECURITY.md
└── README.md
```

The folder tree preserves domain boundaries. It does not imply one Python file per class or unnecessary abstraction; small cohesive modules are preferred.

## 11. Configuration strategy

### Principles

1. Typed settings are loaded once at startup and injected.
2. Environment variables use the `KUBEGUARD_` prefix and `__` for nesting.
3. Non-secret defaults live in code; environment-specific values live in deployment configuration.
4. Secrets come from a secret provider or mounted files and are never committed to `.env`.
5. Unknown production variables and invalid combinations fail startup.
6. Runtime policy changes that require audit/history live in PostgreSQL, not environment variables.

### Configuration groups

| Group | Example keys | Notes |
|---|---|---|
| App | `ENVIRONMENT`, `DEBUG`, `API_PREFIX`, `PUBLIC_BASE_URL` | Debug must fail validation in production |
| Database | `DATABASE_URL_FILE`, pool size, timeout | Prefer mounted secret file over environment secret |
| Identity | OIDC issuer, audience, JWKS cache TTL, cookie settings | No development auth in production |
| HTTP | trusted hosts, CORS origins, body limits, rate-limit policy | No wildcard credentials+CORS |
| Queue | lease duration, heartbeat, worker concurrency | Active mode concurrency defaults to 1 |
| Kubernetes | runner namespace, Job TTL, default ServiceAccount, context | Management context is explicit |
| Tools | image digest, enabled flag, timeout, max output bytes | Version/digest pinned, per tool |
| Artifacts | backend, root/bucket, retention | Local path for development only |
| Reports | allowed formats, template version, max findings | HTML escaping always enabled |
| AI | provider disabled/enabled, model alias, timeout, data policy | Disabled by default; no secret or raw evidence transmission |
| Logging | level, JSON flag, redaction policy | stdout/stderr; no local production log files |
| Security | allowed target suffixes/CIDRs, TLS verify, intrusive kill switch | Global deny switch overrides workspace policy |

Environment profiles are `development`, `test`, `staging`, and `production`. They are selected explicitly; configuration does not silently infer production behavior from hostnames.

## 12. Logging, auditing, and observability strategy

### Three distinct streams

| Stream | Purpose | Examples |
|---|---|---|
| Application logs | Diagnose software behavior | request completed, lease acquired, parser failed |
| Security audit events | Demonstrate who authorized/did what | engagement approved, assessment started, target disabled |
| Tool artifacts | Preserve bounded evidence | vendor JSON, stderr, execution metadata |

They are not interchangeable. Tool output is not copied into application logs, and application logs are not accepted as the authorization audit trail.

### Structured log schema

Required fields:

- `timestamp`, `level`, `service`, `environment`, `event_name`, `message`
- `request_id`, `trace_id` when available
- `workspace_id`, `actor_id` when authorized and appropriate
- `assessment_id`, `tool_run_id`, `target_id`
- `outcome`, `duration_ms`, `error_code`
- build `version` and worker `instance_id`

Rules:

- JSON to stdout/stderr in containers; human-readable console output only in local development.
- UTC timestamps and stable event names.
- Parameterized logging; no exception swallowing.
- Central exception handlers convert known errors to safe Problem Details and log the internal cause once.
- Redact authorization headers, cookies, tokens, kubeconfigs, certificate keys, database URLs, user-supplied secrets, and likely credential patterns.
- Hash or truncate source IPs according to policy.
- Never log complete Kubernetes manifests, Secret objects, raw reports, or AI prompts by default.
- Kubernetes/log platform handles collection and rotation; containers do not maintain mutable log files.

### Audit event requirements

Audit events are append-only and include actor, action, subject, outcome, authorization source, request ID, timestamp, and sanitized metadata. Approval and intrusive-action events include a policy snapshot hash. A hash chain (`previous_hash`, `event_hash`) provides tamper evidence; stronger external/WORM export can be added later.

Minimum audited actions include login outcome, membership change, target create/update/disable, connection test, engagement submission/approval/rejection/revocation, assessment create/start/cancel/finish, active-mode decision, Peirates kill-switch change, report access, finding risk acceptance, and retention deletion.

### Metrics-ready signals

Even if Prometheus/OpenTelemetry is added later, event names will support:

- API latency/error rate;
- queued/running/terminal assessment counts;
- queue age and expired leases;
- per-tool duration/failure/timeout/output size;
- findings by severity/tool/target;
- policy denials and invalid-scope attempts;
- report generation latency;
- AI invocation count, failure, and redaction outcome.

## 13. Security strategy

### Threats and primary controls

| Threat | Primary controls |
|---|---|
| Unauthorized scanning | OIDC, workspace RBAC, approved engagement, scope/time checks at API and worker |
| Scope expansion or SSRF | Canonical target identity, allowlisted endpoint schemes/ports/CIDRs, DNS/IP revalidation, no redirects to private/unapproved destinations |
| Scanner compromise | Separate execution namespace, non-root, read-only filesystem, dropped capabilities, seccomp, resources, network policy, short TTL |
| Credential theft | External secret references, short-lived bound credentials, mounted files, no logs/DB/API echo, immediate cleanup |
| Command injection | No shell, fixed executable, allowlisted flags, typed adapter inputs, no user-provided command text |
| Malicious/huge tool output | Size/time limits, schema validation, streaming collection, parser isolation, HTML escaping |
| Cross-workspace access | Workspace-scoped repositories, permission checks, opaque IDs, negative authorization tests |
| Replay/duplicate execution | Idempotency keys, request hashes, run fingerprints, leases, state-machine guards |
| Denial of service | Rate limits, quotas, bounded concurrency, resource limits, pagination, report size limits |
| Supply-chain compromise | Pinned digests, SBOM, signatures where available, vulnerability scanning, provenance, controlled update process |
| Report XSS/data leakage | Contextual escaping, strict CSP, no raw HTML, authorized downloads, redaction and classification |
| AI prompt injection/leakage | Bounded canonical fields only, strip instructions/markup, no secrets/raw manifests, provider allowlist, output labeling and human review |
| Privilege misuse by approver | Separation of duties, no self-approval for active/intrusive work, reason required, immutable events |

### Execution safety modes

1. `safe_passive`
   - Read-only Kubernetes/API checks and approved registry/database access.
   - Default mode and only mode available without an approved engagement.
   - No state changes and no broad CIDR discovery.

2. `controlled_active`
   - Explicit list of state-changing/probing checks.
   - Named approver different from requester by default.
   - Maintenance window, concurrency one, no automatic retry, enhanced audit, and immediate kill switch.

3. `lab_intrusive`
   - Disposable target must have `is_lab=true` and a lab ownership attestation.
   - Peirates only; never enabled through a general scan profile.
   - Second confirmation, short expiry, isolated network, snapshot/reset plan, no production credentials, and mandatory cleanup evidence.

### Kubernetes hardening baseline

- Separate `kubeguard-system` and `kubeguard-runners` namespaces.
- Enforce the Restricted Pod Security Standard for KubeGuard workloads. Any tool exception requires a documented, tool-specific policy and cannot broaden the whole namespace.
- Dedicated ServiceAccounts; `automountServiceAccountToken: false` unless a pod requires it.
- Namespaced Roles/RoleBindings where possible; no wildcards or `cluster-admin`.
- Bound, audience-scoped, short-lived tokens.
- Default-deny ingress/egress NetworkPolicies with per-tool destinations.
- `runAsNonRoot`, `allowPrivilegeEscalation: false`, `readOnlyRootFilesystem: true`, `capabilities.drop: ["ALL"]`, seccomp `RuntimeDefault`.
- CPU/memory/ephemeral-storage limits, `activeDeadlineSeconds`, Job TTL, quotas, and limit ranges.
- No Docker/container runtime socket mounts.
- Admission checks for signed/pinned images and prohibited privilege fields in production-like environments.
- Backups, PostgreSQL TLS, and encrypted storage.

### AI-assisted remediation policy

AI output is advisory. The deterministic report always includes tool evidence, rule references, and template remediation. AI may add a clearly labeled draft after:

1. canonical fields are selected;
2. secrets, tokens, raw annotations, and unnecessary identifiers are removed;
3. content length is bounded;
4. the provider/data-residency policy allows transmission;
5. output is validated, escaped, and linked to model/prompt-template versions.

AI cannot change finding severity, mark remediation complete, modify a cluster, or choose an intrusive action. If the provider is unavailable or disabled, report generation still succeeds without AI content.

### Responsible-use guardrails

- A global intrusive-mode kill switch defaults to disabled.
- Target ownership/authorization evidence is required and expires.
- The worker re-checks authorization immediately before execution.
- Cancellation terminates jobs, revokes temporary access where possible, and audits cleanup.
- All demos use deliberately vulnerable, disposable labs.
- Documentation explicitly prohibits scanning systems without written permission.

## 14. Key architecture decisions

| Decision | Chosen option | Reason | Revisit trigger |
|---|---|---|---|
| Service topology | Modular monolith API + separate worker | Strong boundaries with manageable FYP operations | Independent team scaling or release cadence |
| Queue | PostgreSQL leases/outbox | No new infrastructure; durable and transactional | Sustained throughput/latency exceeds DB design |
| Tool execution | Ephemeral Kubernetes Jobs | Isolation, cleanup, quotas, observable lifecycle | Non-Kubernetes runner requirement |
| Persistence | Relational core + JSONB metadata | Integrity for lifecycle, flexibility for tool metadata | Analytics scale warrants separate warehouse |
| Artifacts | Port with local/PVC initial adapter | Simple local setup, future object storage | Multi-node production or large artifacts |
| API | REST `/api/v1` + OpenAPI | Stack alignment and broad client support | Streaming/event needs justify additional protocol |
| Frontend | React + TypeScript | Contract safety and maintainability | None expected |
| AI | Optional remediation port | Avoid provider lock-in and make reporting resilient | Approved provider and data policy |
| Legacy tools | Disabled-by-default adapters | Meet project integration goals without treating stale tools as trusted coverage | Maintained fork or removal approval |
| Multi-tenancy | Workspace-scoped data model | Enterprise boundary without premature RLS complexity | External tenants/strong compliance requirements |

## 15. Development roadmap after approval

The phases below are planning only. No later phase starts without completing its gate.

### Phase 2 — Engineering foundation

- Scaffold repository, backend/frontend packages, Docker development environment, PostgreSQL, lint/type/test tooling, pre-commit, CI, configuration, structured logging, health endpoints.
- Write Architecture Decision Records for topology, queue, tool isolation, and secret handling.
- Gate: clean build, typed settings tests, migration smoke test, CI security baseline.

### Phase 3 — Identity, workspaces, targets, and authorization

- Implement OIDC-ready identity abstraction, workspace RBAC, target metadata, secret references, engagement state machine, approvals, and audit events.
- Use a fake target gateway before real scanner access.
- Gate: negative authorization suite, no credential persistence/log leakage, self-approval policy tests.

### Phase 4 — Assessment orchestration

- Implement assessment/tool-run state machines, PostgreSQL leasing, heartbeats, idempotency, cancellation, outbox, and a fake tool adapter.
- Gate: restart recovery, competing-worker tests, expired-lease recovery, duplicate-request tests.

### Phase 5 — Safe execution plane

- Add hardened Kubernetes Job runner and scoped target preflight.
- Integrate Kubescape first, then Trivy, using pinned images and golden parser fixtures.
- Gate: passive-only E2E run against Kind, policy denial tests, timeout/cleanup evidence.

### Phase 6 — Findings and legacy compatibility

- Canonical normalization, deduplication, severity mapping, evidence handling, and triage.
- Add Kubeaudit and passive kube-hunter only as disabled-by-default legacy adapters after compatibility review.
- Gate: parser fuzz/invalid-output tests, provenance visible, no raw HTML or secrets.

### Phase 7 — Reporting and remediation

- Deterministic HTML templates, ReportLab PDF, report storage/download authorization, optional AI remediation port with redaction and provenance.
- Gate: visual review, malicious-output escaping tests, AI-disabled success path, PDF/HTML parity checks.

### Phase 8 — Frontend

- Implement authenticated shell, targets, engagements, assessments, findings, reports, audit, accessibility, and responsive UI.
- Generate or validate client types from OpenAPI.
- Gate: role-based UX tests, E2E workflows, accessibility checks, no token persistence in local storage.

### Phase 9 — Controlled active lab

- Implement explicit controlled-active kube-hunter checks and Peirates lab workflow separately.
- Add lab attestation, second confirmation, kill switch, no-retry semantics, network isolation, and environment reset.
- Gate: disposable-lab-only demonstration, cleanup verification, documented legal/ethical controls.

### Phase 10 — Production hardening and release

- Kustomize overlays, NetworkPolicies, Pod Security, backups/restore test, image signing/SBOM, dependency scanning, SAST, DAST, threat-model review, performance and failure testing.
- Gate: release checklist, recovery evidence, security test report, tagged reproducible images.

## 16. Phase 1 acceptance checklist

- [x] Control, execution, data, and presentation planes defined.
- [x] Component responsibilities and trust boundaries defined.
- [x] Clean backend dependency rule and worker lifecycle defined.
- [x] Frontend feature architecture and routes defined.
- [x] Relational model, constraints, classifications, and retention proposed.
- [x] Versioned REST resources, statuses, errors, idempotency, and authorization defined.
- [x] Enterprise target folder hierarchy designed.
- [x] Typed configuration and secret strategy defined.
- [x] Application logging, audit events, artifacts, and metrics-ready signals separated.
- [x] Threats, safety modes, Kubernetes hardening, AI safety, and responsible-use guardrails defined.
- [x] Approval-gated implementation roadmap defined.
- [ ] Project owner approval received.

## 17. References informing the design

- [Kubernetes Security Checklist](https://kubernetes.io/docs/concepts/security/security-checklist/)
- [Kubernetes RBAC Good Practices](https://kubernetes.io/docs/concepts/security/rbac-good-practices/)
- [Kubernetes authentication hardening guidance](https://kubernetes.io/docs/concepts/security/hardening-guide/authentication-mechanisms/)
- [Kubescape scanning documentation](https://kubescape.io/docs/scanning/)
- [Trivy Kubernetes scanning documentation](https://trivy.dev/docs/latest/target/kubernetes/)
- [kube-hunter repository and maintenance notice](https://github.com/aquasecurity/kube-hunter)
- [Kubeaudit archived repository and deprecation notice](https://github.com/Shopify/kubeaudit)
- [Peirates repository and explicit attack warning](https://github.com/inguardians/peirates)

## Approval gate

No application, scanner, database, frontend, Docker, or Kubernetes code should be generated until the project owner approves this Phase 1 design or requests revisions.
