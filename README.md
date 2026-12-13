# Paper C harness

Private until gate C0 and PRD-10. Code is Apache-2.0 (`LICENSE`); the data licence is chosen in PRD-10.

Every step runs in the pinned Docker image (`make image`, PRD-01): `tool` mode has no network,
`net` mode is only for steps that fetch from the internet, and only model calls get the key.
The host needs only `make`, `git` and Docker. Start with `make check-env`.

The plan, PRDs and rules are in `../README.md`, `../prd/` and `../AGENTS.md`.
