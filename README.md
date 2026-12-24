# ElevenVector

**Automated football intelligence and weekly match analysis board**

Combines scheduled Python data ingestion pipelines with a web frontend to surface match status, feature readiness, and retry telemetry across weekly boards.

![License](https://img.shields.io/badge/license-MIT-blue.svg)

## Preview

![ElevenVector preview](./docs/screenshots/preview.png)

## Features

- **Automated Data Pipelines** - Scheduled Python workflows collect and normalize football fixture data
- **Weekly Intelligence Board** - Displays match status, feature readiness, and retry timestamps in the web UI
- **Fork-Safe Automation** - Scheduled GitHub Actions workflows guard against running on unconfigured forks
- **Reproducible Python Env** - Managed with `pyproject.toml`, `uv.lock`, and `Makefile` shortcuts

## Tech Stack

| Layer | Technology |
|-------|------------|
| Web Frontend | Next.js / TypeScript (`apps/`) |
| Data Pipeline | Python, `uv`, `pytest` (`python/`) |
| Automation | GitHub Actions, Docker Compose |

## Project Structure

```text
elevenvector/
├── apps/           # Web frontend application
├── api/            # API handlers
├── analysis/       # Analysis modules
├── python/         # Data ingestion pipelines and tests
├── packages/       # Shared packages
├── db/             # Database files
└── docs/           # Documentation
```

```mermaid
flowchart LR
  Workflow["GitHub Actions / Python"] --> Data["Processed Match Data"]
  Data --> Board["Weekly Intelligence Board (Web UI)"]
```

## Quick Start

```bash
cp .env.example .env.local
npm install
npm run build
pytest python/tests
```

## License

MIT — see [LICENSE](./LICENSE).
