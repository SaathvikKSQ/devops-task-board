# Phase 1 evidence (Tasks 1.1, 1.2 and image publishing)

Output from local runs on the EC2 server, 2027-01-01.

| File | What it shows |
|---|---|
| `01-build.txt` | The Docker image builds |
| `02-ruff.txt` | No lint errors |
| `03-unit-tests.txt` | 58 unit tests pass |
| `04-bandit.txt` | No code security findings (one explained exception: listening on 0.0.0.0) |
| `05-pip-audit.txt` | No known vulnerable Python packages |
| `06-gitleaks.txt` | No secrets in the Git history |
| `07-trivy.txt` | No HIGH or CRITICAL vulnerabilities in the image |
| `08-api-tests.txt` | 12 API tests pass against the running container |
| `09-actionlint.txt` | Workflow files are valid |
| `10-container-runtime.txt` | Non-root user, read-only app files, logs on stdout, clean stop |
| `11-gates-fail-on-bad-code.txt` | The checks fail when bad code is added to a throwaway copy |
| `12-dashboard.png` | A task created through the API appears in the dashboard |
