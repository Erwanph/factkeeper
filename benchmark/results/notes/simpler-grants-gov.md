# simpler-grants-gov session notes

## What this project is

- Simpler.Grants.gov: HHS modernization of Grants.gov (post, find, share, apply for federal financial assistance).
- Open source, US public domain (CC0). Repo: `HHS/simpler-grants-gov`.
- Monorepo. Trunk-based development; squash merge to `main`; continuous deployment to dev. Releases use CalVer (`YYYY.MM.DD-N`) and trigger CD to prod/training.
- Core apps: Python/Flask API, Next.js frontend, Python analytics pipeline, Drupal 11 headless CMS. Infrastructure is Terraform on AWS.

## Where things are

- `./api` — Flask API (src, tests, migrations, Dockerfile, Makefile).
- `./frontend` — Next.js app (src, tests, e2e, Storybook).
- `./analytics` — Python ETL/CLI for GitHub data into Postgres + Metabase.
- `./cms` — Drupal 11 headless CMS (Docker, Composer).
- `./infra` — Terraform: `accounts/`, `app/<name>/` (build-repository, database, service), `modules/`, `networks/`, `project-config/`.
- `./documentation` — guides, API docs, infra ops, ADRs, wiki content.
- `./.github` — workflows, actions (ssl-checker), linters, PR template.
- `./bin` — infrastructure helper scripts (`run-command`, `terraform-init`, etc.).
- `./forms` — TypeSpec form library (specs, emitters, parity tests, site).

## How it is built and run

### Local API
- Requires Docker (default) or `PY_RUN_APPROACH=local` (native).
- `cd api && make init && make start` (or `make run-logs`).
- App at `http://localhost:8080`, docs at `/docs`, Mailpit at `http://localhost:8025`.
- Deps: `uv`, `pyproject.toml` / `uv.lock`. Commands: `make test`, `make format`, `make lint`, `make db-seed-local`, `make db-migrate`.
- Local services: Postgres, OpenSearch, S3Mock, elasticMQ, mock OAuth2, mock SOAP, Mailpit.

### Local frontend
- `cd frontend`, Node from `.nvmrc`, `npm install && npm run local` (dev) or `npm run build && npm start` (prod).
- `npm test` (Jest), `npm run test:e2e` (Playwright, needs local API seeded and running), `npm run all-checks`.
- Env: `.env.local` (gitignored), `.env.development` (tracked). `API_URL`, `API_GW_AUTH`, `NEW_RELIC_*`.

### Local analytics
- `cd analytics && make install && make unit-test`. Docker Postgres default. `uv`, `pyproject.toml`.

### Infrastructure / deploy
- AWS auth via SSO: `aws sso login --sso-session grants-sso`, then `export AWS_PROFILE=<dev|staging|training|prod>`. Verify with `aws sts get-caller-identity`.
- Terraform: `make infra-update-app-service APP_NAME=api ENVIRONMENT=dev` (also `build-repository`, `database`, `network`, `current-account`). Backend config per env: `<env>.s3.tfbackend`. State locking moving from DynamoDB to S3 native (`use_lockfile = true`).
- ECS one-off task: `./bin/run-command api <env> '["flask", "some-command"]'`.
- Releases: draft on GitHub with CalVer tag; publishing triggers `cd-api.yml` / `cd-frontend.yml`.

### CI/CD
- `.github/workflows/`: per-app `ci-<app>`, `cd-<app>`, reusable `deploy.yml`, `database-migrations.yml`, `build-and-publish.yml`.
- Lint workflows prefixed `lint-` or `ci-`; run from `linters/` subdir.
- SSL checker action: `.github/actions/ssl-checker` (TS, rollup to `dist/index.js`, commit built JS too).

## Important decisions (ADRs, date + reason)

- 2022-10-04: CI/CD interface via Makefile (`release-build/publish/deploy`) so template-infra can reuse logic across stacks.
- 2022-10-05: Custom GitHub OIDC for AWS (not Terraform registry module) — simpler, auditable, full control.
- 2022-10-07: ECR managed in prod account module — works for single or multi-account.
- 2023-05-09: Separate `.tfbackend`/`.tfvars` files per env; single root module per layer — reduces env drift, DRY backend config.
- 2023-05-25: Database infra in separate layer; DB users provisioned via Lambda (VPC access, no public DB).
- 2023-06-05: DB migrations run from ECS task using app image; roll forward, not roll back.
- 2023-06-29: GitHub Actions as CI/CD task runner (FedRAMP marketplace, free, reusable actions).
- 2023-06-30: Python for API (Nava/HHS familiarity, data/ETL fit).
- 2023-07-05: PostgreSQL on RDS (relational NOFO/grant data, ACID, Python libs).
- 2023-07-07: Flask + APIFlask (OpenAPI from code, Nava template).
- 2023-07-10: TypeScript for frontend (strong typing, JS ecosystem).
- 2023-07-14: Next.js (SSG + SSR + client rendering, Nava template).
- 2023-07-20: ECS with Fargate; USWDS design system.
- 2023-08-21: Trunk-based dev, squash merge, CalVer releases.
- 2023-09-07/09-11: Consolidate infra config into `app-config`; separate app infra into layers (account, network, build repo, database, service).
- 2023-11-28: Feature flags via AWS Evidently, managed in AWS Console (product autonomy).
- 2023-12-06: Alembic for DB migrations (SQLAlchemy integration, autogenerate).
- 2024-03-04: New Relic for logging/monitoring/APM.
- 2024-03-19: Postgres for analytics/dashboard storage.
- 2024-04-10: Metabase for BI dashboards.
- 2024-10-02: OpenSearch (managed AWS) for search backend.
- 2024-10-18: S3 for document/attachment storage (2 buckets: published, draft).
- 2025-01-02: Monorepo strategy — `simpler-grants-gov` (FE/BE/analytics), `simpler-grants-pdf-builder`, `simpler-grants-protocol`, `grants-product-and-delivery`.
- 2025-08-28: Fider for co-planning/feature voting.
- 2025-09-04: AWS API Gateway for API key/quota management (10k key limit noted).
- 2026-01: Self-hosted Drupal CMS (FedRAMP path, Nava expertise, lowest TCO).

## What changed over time

- Python linting: Flake8 → Ruff (faster, broader rules).
- Log forwarding: Fluent Bit/FireLens sidecar → Lambda forwarders (ECS, ALB, RDS, OpenSearch, ClamAuth); no per-task overhead, license key from SSM at runtime.
- Public wiki: GitHub Wiki → GitBook (content review, GitHub sync).
- Bounty/paid contributor program started mid-2026 (US citizens only, W-9 at $2,000/yr, Tremendous payouts).
- CMS added 2026 (Drupal) for editorial content; frontend reads via JSON:API.
- SOAP Notary layer for backward-compatible S2S SOAP access during migration.
- CommonGrants protocol endpoints added to API (wraps existing OpenSearch/v1 search).
- Analytics vulnerability finding schema proposed (scan/finding/episode/observation model).

## Common commands & gotchas

- PR title: `[Issue N] Description`; branch: `[handle]/[issue-number]-[description]`.
