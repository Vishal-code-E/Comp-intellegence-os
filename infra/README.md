# infra

- The backend image is `apps/backend/Dockerfile`: one image for API, worker, beat,
  migrations and fixture server (modular monolith; split only when measured load requires it).
- Pilot/staging infrastructure is not set up yet. The recommendation (Railway) and its
  steps are in `docs/production-readiness.md`, B1.
- `monitoring/`: Prometheus scrape config, alert rules (with tests) and the Grafana
  dashboard. See `docs/observability.md`.
