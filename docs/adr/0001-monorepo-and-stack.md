# 0001: One monorepo with a shared library, FastAPI and Next.js

Date: 2026-12-18. Status: accepted.

## Context
Nine dashboard sections share market data, curves, pricers and risk. Reviewers need to see that reuse, and one person maintains everything.

## Decision
One repository. Python library `qcore` for all maths and data models; Python services under `services/`, with FastAPI for the API; one Next.js app for the dashboard and landing page. A uv workspace links the Python packages.

## Options considered
- **One repo per section:** clean boundaries, but every change to a pricer means coordinated releases across repos, and the reuse story is invisible.
- **Python-only UI (Streamlit, Dash):** faster to start, but weaker for a multi-page app with shared navigation and live updates, and less like production front-office tooling.

## Trade-offs accepted
CI runs on every change even when only one section moved; Python and TypeScript tooling live side by side.
