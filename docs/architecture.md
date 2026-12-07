# Architecture

NATS Uptime Bot is an event-driven uptime monitor. The Django API holds
the data. NATS (with JetStream) carries events between the components. On
Kubernetes, Argo Events starts one probe workflow for each check.

## Components

| Component | Location | Role |
|-----------|----------|------|
| **API** | `api/`, `natsUptimeBot/` | Django 5.2 + Django REST Framework. CRUD for targets, checks and results at `/api/`. |
| **NATS integration** | `nats_integration/` | Django signals that publish model events to NATS (`check.created`, `check.deleted`, `result.created.<check_id>`). |
| **PostgreSQL** | `docker-compose.yml`, `k8s/pg/` | Stores `Target`, `Check` and `Result` rows. |
| **NATS + JetStream** | `nats.conf` | Message broker. Port `4222` for clients (Django, Argo Events) and port `9222` for WebSockets (the UI). |
| **UI** | `ui/` | React + TypeScript dashboard. Uses the REST API to manage checks and NATS over WebSockets (`nats.ws`) to stream live results. |
| **Probe** | `checks/` | `http_check.py` sends a request to a target on each interval and posts every result back to the API. |
| **Argo Events** | `k8s/argo_events/` | Listens to `check.created` / `check.deleted` and creates or deletes the probe `Workflow` for that check. |

## System overview

```mermaid
flowchart LR
    user([User])

    subgraph Browser
        ui[React UI<br/>ui/]
    end

    subgraph Backend
        api[Django REST API<br/>api/]
        sig[NATS publisher<br/>nats_integration/]
        db[(PostgreSQL)]
    end

    nats{{NATS + JetStream<br/>:4222 / ws :9222}}

    subgraph Kubernetes
        argo[Argo Events<br/>EventSource + Sensor]
        probe[Probe workflow<br/>checks/http_check.py]
    end

    target[(Monitored target)]

    user --> ui
    ui -- "REST: create / list / delete checks" --> api
    api <--> db
    api -- "post_save / post_delete signals" --> sig
    sig -- "check.created<br/>check.deleted<br/>result.created.&lt;id&gt;" --> nats
    nats -- "check.created / check.deleted" --> argo
    argo -- "create / delete Workflow" --> probe
    probe -- "HTTP HEAD" --> target
    probe -- "POST /api/results/" --> api
    nats -- "result.created.&lt;id&gt; (WebSocket)" --> ui
```

## Data model

```mermaid
erDiagram
    Target ||--o{ Check : has
    Check ||--o{ Result : produces

    Target {
        int id
        string domain_name
    }
    Check {
        int id
        int target_id
        string name "unique"
        json data "method, interval, status codes, headers..."
    }
    Result {
        int id
        int check_field_id
        datetime timestamp
        json data "status_code, reason, response_time..."
    }
```

## Check lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as React UI
    participant API as Django API
    participant DB as PostgreSQL
    participant NATS as NATS / JetStream
    participant Argo as Argo Events
    participant Probe as Probe workflow
    participant Target

    User->>UI: Add check
    UI->>API: POST /api/checks/
    API->>DB: INSERT Check
    API-)NATS: publish check.created
    NATS-)Argo: check.created event
    Argo->>Probe: create Workflow (probe.sh <event>)

    loop every check interval
        Probe->>Target: HTTP HEAD
        Target-->>Probe: status, headers, latency
        Probe->>API: POST /api/results/
        API->>DB: INSERT Result
        API-)NATS: publish result.created.<check_id>
        NATS-)UI: result (WebSocket subscription)
        UI-->>User: live chart / table update
    end

    User->>UI: Delete check
    UI->>API: DELETE /api/checks/<id>/
    API->>DB: DELETE Check (cascades to Results)
    API-)NATS: publish check.deleted
    NATS-)Argo: check.deleted event
    Argo->>Probe: delete Workflow
```

## NATS subjects

| Subject | Published by | Consumed by | Payload |
|---------|--------------|-------------|---------|
| `check.created` | `nats_integration/signals.py` (new `Check`) | Argo Events create sensor | Serialized `Check` with nested `target` |
| `check.deleted` | `nats_integration/signals.py` (deleted `Check`) | Argo Events delete sensor | Serialized `Check` |
| `result.created.<check_id>` | `nats_integration/signals.py` (new `Result`) | UI (`UptimeTable`, `CheckDetails`) through the JetStream stream `chartresut` (`result.created.*`) | Serialized `Result` |

Publishing never blocks or breaks the API. `publish_to_nats` gives up
quickly when NATS cannot be reached, logs the error and returns `False`,
so the HTTP request still succeeds.

## Deployment

- **Local development**: `docker compose up` (or `make compose`) starts
  `nats_uptime_bot` (Django on `:8000`), `postgres` (`:5432`), `nats`
  (`:4222`, WebSocket `:9222`) and `ui` (`:3000`). Settings come from
  `natsUptimeBot/settings/local.py`.
- **Kubernetes**: PostgreSQL is installed with the Bitnami Helm chart,
  NATS with the NATS Helm charts and Argo Events from its quick start. See
  [`k8s/README.md`](../k8s/README.md). Settings come from
  `natsUptimeBot/settings/production.py`. Production images are built
  from `Dockerfile.prod`, `ui/Dockerfile.prod` and `checks/Dockerfile`.

The Argo Events probe flow only runs on Kubernetes. In local development
nothing creates probes for you: run `checks/http_check.py` by hand, or
post results with `curl` (see the [README](../README.md#api-usage)).
