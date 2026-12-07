# NATS Uptime Bot

An event-driven uptime monitor built with **Django REST Framework**, **NATS JetStream**,
**React** and **Argo Events**.

You add a check in the UI. Django stores it and publishes a `check.created` event to NATS.
Argo Events starts a probe workflow that sends requests to the target and posts results
back to the API. Each new result is published to NATS again and streamed live to the
dashboard over WebSockets.

## Contents

- [Architecture](#architecture)
- [Project layout](#project-layout)
- [Getting started](#getting-started)
- [Development commands](#development-commands)
- [API usage](#api-usage)
- [Further docs](#further-docs)

## Architecture

```mermaid
flowchart LR
    ui[React UI] -- REST --> api[Django API]
    api <--> db[(PostgreSQL)]
    api -- "check.created / check.deleted<br/>result.created.&lt;id&gt;" --> nats{{NATS JetStream}}
    nats -- "check events" --> argo[Argo Events]
    argo -- "create / delete Workflow" --> probe[Probe<br/>checks/http_check.py]
    probe -- HTTP --> target[(Target)]
    probe -- "POST /api/results/" --> api
    nats -- "results over WebSocket" --> ui
```

See **[docs/architecture.md](docs/architecture.md)** for the component breakdown, data
model, check lifecycle sequence diagram and the list of NATS subjects.

### Data model

| Model | Fields |
|-------|--------|
| `Target` | `domain_name` |
| `Check` | `target` → `Target`, `name` (unique), `data` (JSON: method, interval, status codes, headers, …) |
| `Result` | `check_field` → `Check`, `timestamp`, `data` (JSON: status code, reason, response time, …) |

## Project layout

| Path | Description |
|------|-------------|
| `api/` | Django app: models, serializers and REST views for targets, checks and results |
| `nats_integration/` | Signals that publish model events to NATS |
| `natsUptimeBot/` | Django project: settings (`local`, `production`) and URLs |
| `ui/` | React + TypeScript dashboard ([ui/README.md](ui/README.md)) |
| `checks/` | HTTP probe container used by the Argo workflows ([checks/README.md](checks/README.md)) |
| `k8s/` | Kubernetes manifests and setup notes: Argo Events, ArgoCD, PostgreSQL, NATS ([k8s/README.md](k8s/README.md)) |
| `docs/` | Project documentation |

## Getting started

### Prerequisites

- [Docker](https://docs.docker.com/engine/install/) with Docker Compose
- [GNU Make](https://www.gnu.org/software/make/)

### Run the stack

```sh
git clone git@github.com:ahmed-kino/natsUptimeBot.git
cd natsUptimeBot
cp .envrc.example .envrc   # then fill in the values
printf 'REACT_APP_API_URL=http://127.0.0.1:8000\nREACT_APP_NATS_SERVER=ws://127.0.0.1:9222\n' > ui/.envrc
make compose               # docker compose up
```

`docker-compose.yml` loads `ui/.envrc` for the `ui` service, so create it before
`make compose`. The file is gitignored. It holds two variables:

| Variable | Local value | Notes |
|----------|-------------|-------|
| `REACT_APP_API_URL` | `http://127.0.0.1:8000` | Base URL of the Django API. Leave out `/api`: the UI appends `/api/checks/` itself. |
| `REACT_APP_NATS_SERVER` | `ws://127.0.0.1:9222` | NATS WebSocket endpoint |

| Service | URL |
|---------|-----|
| Django API | http://127.0.0.1:8000/api/ |
| Django admin | http://127.0.0.1:8000/admin/ |
| React UI | http://127.0.0.1:3000 |
| NATS (client / WebSocket) | `nats://127.0.0.1:4222` / `ws://127.0.0.1:9222` |
| PostgreSQL | `127.0.0.1:5432` |

### Run migrations

```sh
make shell   # open a shell in the API container
make init    # makemigrations + migrate
```

## Development commands

Run these inside the API container (`make shell`).

| Command | Description |
|---------|-------------|
| `make test` | Run the Django test suite. Needs PostgreSQL. NATS is mocked. |
| `make format` | Format code with `black` |
| `make sort` | Sort imports with `isort` |
| `make fmt` | `format` + `sort` |
| `make init` | Create and apply migrations |
| `make clean` | Reset the database. ⚠️ **This also deletes every `*/migrations` directory.** |

Run these from the host:

| Command | Description |
|---------|-------------|
| `make compose` | Start the full stack with Docker Compose |
| `make shell` | Open a shell in the API container |
| `make db` | Open `psql` in the PostgreSQL container |
| `make build` / `make push` | Build / push the production API image (`Dockerfile.prod`) |
| `make build-ui` / `make push-ui` | Build / push the production UI image |

### Dependencies

- `requirements.txt`: runtime dependencies (Python 3.13, Django 5.2 LTS), installed by `Dockerfile.prod`
- `requirements-dev.txt`: runtime dependencies plus dev tools (`black`, `isort`, `ipdb`), installed by the dev `Dockerfile`

## API usage

Base URL: `http://127.0.0.1:8000/api/`

| Endpoint | Methods |
|----------|---------|
| `targets/`, `targets/<id>/` | `GET`, `POST` / `GET`, `PUT`, `PATCH`, `DELETE` |
| `checks/`, `checks/<id>/` | `GET`, `POST` / `GET`, `PUT`, `PATCH`, `DELETE` |
| `results/`, `results/<id>/` | `GET`, `POST` / `GET`, `PUT`, `PATCH`, `DELETE` |

### Create a target

```sh
curl -X POST -H "Content-Type: application/json" \
  -d '{"domain_name": "https://example.com"}' \
  http://127.0.0.1:8000/api/targets/
```

### Create a check

If no target with this `domain_name` exists yet, the API creates it. A
`check.created` event is published to NATS.

```sh
curl -X POST -H "Content-Type: application/json" -d '{
  "target": {"domain_name": "https://example.com"},
  "name": "example-http",
  "data": {
    "method": "GET",
    "interval": "5",
    "status_code": ["[200 - 299]"],
    "headers": {"auth": "some token"}
  }
}' http://127.0.0.1:8000/api/checks/
```

### Create a result

The probe usually sends this request. A `result.created.<check_id>` event is published
to NATS.

```sh
curl -X POST -H "Content-Type: application/json" -d '{
  "check_id": 1,
  "timestamp": "2023-07-18T09:30:00+02:00",
  "data": {"status_code": 200, "reason": "OK", "response_time": "123.45"}
}' http://127.0.0.1:8000/api/results/
```

### List resources

```sh
curl http://127.0.0.1:8000/api/targets/
curl http://127.0.0.1:8000/api/checks/
curl http://127.0.0.1:8000/api/results/
```

<details>
<summary>Example responses</summary>

`GET /api/checks/`

```json
[
  {
    "id": 1,
    "target": {"id": 1, "domain_name": "https://example.com"},
    "name": "example-http",
    "data": {"method": "GET", "interval": "5", "status_code": ["[200 - 299]"]}
  }
]
```

`GET /api/results/`

```json
[
  {
    "id": 1,
    "check_id": 1,
    "timestamp": "2023-07-18T07:30:00Z",
    "data": {"status_code": 200, "reason": "OK", "response_time": "123.45"}
  }
]
```

</details>

## Further docs

- [docs/architecture.md](docs/architecture.md): architecture, data model and event flow
- [checks/README.md](checks/README.md): probe image and the event payload it expects
- [k8s/README.md](k8s/README.md): Kubernetes setup (Argo Events, ArgoCD, PostgreSQL, NATS)
- [ui/README.md](ui/README.md): UI scripts
