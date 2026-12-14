# AGENTS.md — HIS Speech-to-Text API (provider side)

## Goal
Build, harden, deploy and document an **on-prem Persian speech-to-text HTTP API** (faster-whisper).
The HIS developer is only an **API consumer**; HIS-side UI/recording code is out of scope.

## Hard rules
1. **Plan, then approve.** Before each phase in `docs/04-tasks.md`, post a short plan (files, steps, risks) and WAIT for approval.
2. **No Docker.** Deploy with NSSM (Windows) or systemd (Linux). See `docs/06-deployment-ops.md`.
3. **Contract is law.** `docs/openapi.yaml` + `docs/03-api-spec.md` define `/v1`. Never remove/rename fields or change meanings in `/v1`; additive changes only. Breaking change => propose `/v2`. Keep the spec and code in sync in the same change.
4. **Privacy (patient data):**
   - Never persist audio beyond the request; delete temp files in `finally`.
   - Never log or store transcript text or audio content. Logs/usage: metadata only.
   - No external/cloud calls, no telemetry.
5. **Security:** API keys are stored hashed only; plaintext shown once at creation. No secrets in git (`.env`, `*.db` ignored). Constant error format; error messages must not echo content.
6. **Single instance:** run uvicorn with one worker (GPU model + in-memory rate limit). Do not introduce multi-process without redesigning limits.
7. **Tests:** all tests in `server/tests` must pass (`pytest -q`) before reporting a phase done. Add tests for every new behavior or bug fix.
8. **Don't build the HIS client.** `integration/` is a reference kit for the HIS programmer; only keep it accurate and in sync with the API.

## Stack
Python 3.10+, FastAPI, faster-whisper, SQLite (keys + usage), uvicorn.

## Definition of done (per phase)
- Acceptance criteria in `docs/04-tasks.md` verified, with evidence (command output / test results).
- `pytest -q` green. Docs/OpenAPI updated if behavior changed.
- Privacy checks pass (no content in logs, DB, temp dir).
- Short change summary + remaining risks reported.
