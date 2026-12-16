# infra

- `docker/python.Dockerfile`: one image for API, worker, beat, migrations and fixture server
  (modular monolith; split only when measured load requires it).
- Pilot/staging infrastructure (managed Postgres, private Redis, object storage lifecycle,
  backups) is not defined yet.
