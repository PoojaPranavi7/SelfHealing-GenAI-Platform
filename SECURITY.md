# Security

## Image signatures

Release images are signed with keyless Cosign. GitHub Actions OIDC is the identity (`id-token: write`). No private key is generated or stored. The SPDX SBOM is attached as an in-toto predicate on the same image digest.

Replace `{{OWNER}}` with the GitHub owner and `${IMAGE}` with `ghcr.io/{{OWNER}}/genai-gateway:<tag>`.

```bash
cosign verify --certificate-identity-regexp '^https://github.com/{{OWNER}}/self-healing-genai-platform/.github/workflows/image.yml@refs/tags/' --certificate-oidc-issuer https://token.actions.githubusercontent.com ${IMAGE}
```

## Scan exceptions

Scans fail closed. `pip-audit` does not use `--ignore-unfixed`. This repository has no ignore list.

## Adding a time-bounded exception

An exception is a temporary waiver for one finding. It is valid only when the pull request that adds it includes every item below.

1. The finding id (Bandit test id, Checkov check id, Trivy vulnerability id, or pip-audit vulnerability id) and the path it applies to.
2. A JIRA issue or GitHub issue link. A waiver without that link is not accepted.
3. An expiry date, `YYYY-MM-DD`, that is still in the future on the day the pull request merges.
4. The reason the finding cannot be fixed before that date.

Record the waiver in the Active exceptions section of this file. If a tool flag is also required, put the same issue link and expiry date in a comment on that flag in the same pull request:

- Bandit: `# nosec Bxxx expires:YYYY-MM-DD issue:<url>`
- Checkov: a `skip-check` entry whose comment contains `expires:YYYY-MM-DD` and `issue:<url>`
- Trivy: a `.trivyignore` line with the vulnerability id, `exp:YYYY-MM-DD`, and the issue link
- pip-audit: `--ignore-vuln <id>` only next to a workflow comment with `expires:YYYY-MM-DD` and `issue:<url>`

Do not use `pip-audit --ignore-unfixed`.

Delete the waiver and the tool flag on or before the expiry date. A waiver past that date is not valid.

## Active exceptions

None.
