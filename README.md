# ElevenVector

Automated football intelligence and weekly match analysis board (`by BizneScope / Nazov Ventures`).

![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

## Overview

- Collects and processes football fixture and performance data via scheduled Python workflows.
- Surfaces weekly intelligence boards, match status, and retry metadata in a web frontend.
- Guards scheduled GitHub Actions jobs to the upstream repository so forks do not consume private secrets.

## Architecture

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
```

Run Python workflow tests:

```bash
pytest python/tests
```
