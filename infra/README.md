# infra

- The backend image is `apps/backend/Dockerfile`: one image for API, worker, beat,
  migrations and fixture server (modular monolith; split only when measured load requires it).
- Pilot/staging infrastructure (managed Postgres, private Redis, object storage lifecycle,
  backups) is not defined yet.
- `monitoring/`: Prometheus scrape config, alert rules (with tests) and the Grafana
  dashboard. See `docs/observability.md`.
