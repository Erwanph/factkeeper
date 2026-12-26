# Cloud Platform team notes

## What this project is

- Ministry of Justice Cloud Platform team repository.
- Public-facing documentation, feature work, enhancements, and issues.
- Work tracked in GitHub issues and a team GitHub Project (orgs/ministryofjustice/projects/65).
- Part of a family of repos named `cloud-platform-*`; team-facing ones use `cloud-platform-terraform-*`.
- The platform is being rebuilt as "Container Platform" (CP30) on the Modernisation Platform. The old platform is CP2.

## Where things live

- `README.md` — repo overview and list of related repos.
- `architecture-decision-record/` — CP2 ADRs, numbered `NNN-Title.md`.
- `architecture-decision-record/cp30/` — CP30 ADRs, `ADR-NNN-kebab-case.md`, independent numbering.
- `runbooks/` — source for runbooks.cloud-platform.service.justice.gov.uk, compiled by a GitHub Action.
- `scripts/` — helper scripts, e.g. `eks-updates.sh`, `eks-addon-updates.sh`.
- `cmd/create-upgrade-issues/` — Go tool that parses an upgrade template and creates one GitHub issue per `## Issue` section.
- `cidr-allocation.md` — CIDR register: `10.41.0.0/16` live, `10.195.0.0/16` non-live, `100.64.0.0/10` pods.
- `.github/ISSUE_TEMPLATE` and `.github/PULL_REQUEST_TEMPLATE` — story, firebreak, support request, K8s upgrade, PR templates.

## Core repos

- `cloud-platform` (this repo) — docs, issues, ADRs.
- `cloud-platform-environments` — user namespaces and AWS resources (YAML + Terraform).
- `cloud-platform-infrastructure` — core platform infrastructure (VPC, EKS, components).
- `cloud-platform-user-guide` — user-facing documentation.
- Dozens of `cloud-platform-terraform-*` modules (ingress, gatekeeper, monitoring, logging, cert-manager, etc.).
- `cloud-platform-tools-image` — Docker image with pipeline tools.
- `cloud-platform-cli` — being decommissioned (ADR-041).

## How it is built and run (CP2, current live)

- Infrastructure as Code with Terraform.
- Service teams define a namespace in `cloud-platform-environments`: Kubernetes YAML (namespace, limits, network policy) and Terraform (AWS resources).
- PR reviewed by the Cloud Platform team, merged to main.
- Apply pipeline (Concourse CI on the manager cluster) applies YAML to Kubernetes and Terraform to AWS.
- Namespaces isolated by RBAC and NetworkPolicy; teams get namespace-scoped kubectl credentials.
- GitHub is the identity provider (Auth0 OIDC broker); Kuberos issues kubeconfigs.
- Container images stored in ECR.
- Networking: AWS VPC CNI for pod IPs, Calico for network policy only, shared NGINX ingress controller.
- Logging: Fluent Bit sends app logs to OpenSearch (30 days) and CloudWatch; OpenSearch Dashboards for search.
- Monitoring: self-managed Prometheus + Thanos + Grafana (~£7k/month pain point).
- Clusters: `live`, `live-2`, `manager` (Concourse), plus ephemeral test clusters.

## How it is built and run (CP30, target state)

- Multi-account, multi-cluster on the Modernisation Platform (ADR-042, 2026-01-02).
- One live and one non-live cluster per business unit (ADR-048, 2026-06-05); cluster accounts hold user AWS resources (ADR-049).
- EKS with private endpoints (ADR-045); access via SSM Session Manager relay.
- EKS Auto Mode with Karpenter for scaling (ADR-047); all user images in ECR (ADR-046).
- GitHub Actions replaces Concourse (ADR-040, 2026-01-02); Concourse and management cluster decommissioned.
- GitOps: EKS Capability for Argo CD, two hubs (live and non-live), per-BU AppProjects, monorepo `container-platform-environments` (ADR-002, ADR-018).
- User Terraform deployed via one GitHub Actions workflow with a job matrix; one state bucket per BU, one workspace per environment (ADR-019).
- Observability: AMP + AMG + ADOT being validated against CloudWatch Container Insights + AMG (ADR-005, PoC).
- Logging: Fluent Bit multi-output to S3 (archive), CloudWatch (30 days ops), OpenSearch (full-text search, one shared cluster per environment) (ADR-017).

## Important decisions (date — decision — reason)

- 2018-04-10 — Use Kubernetes (ADR-004) — market leader, managed services available, MOJ precedent.
- 2018-04-09 — GitHub as identity provider (ADR-006) — single source of users and teams, SSO.
- 2018-04-06 — ECR as container registry (ADR-007) — managed, less ops than self-hosted Docker Registry.
- 2019-06-01 — One cluster for dev/staging/prod (ADR-012) — namespaces isolate workloads, avoids cluster drift, lower ops cost.
- 2019-08-01 — Build own cluster with kOps, not EKS (ADR-014) — EKS was alpha; IAM auth overhead; OIDC/Auth0 easier.
- 2020-03-23 — All namespaces on latest Terraform module versions (ADR-015) — avoids hard upgrade paths from old versions.
- 2021-09-16 — Multi-cluster accepted (ADR-036) — split prod/non-prod; reduce blast radius, derisk upgrades.
- 2022-07-04 — Drop TLS 1.0/1.1, add 1.3 (ADR-035) — NCSC guidance, modern browsers.
- 2024-11-11 — Move to EKS (ADR-022) — managed control plane and nodes, smoother upgrades, less ops stress than kOps.
- 2024-11-11 — Logging to AWS OpenSearch (ADR-023) — replaces self-managed Elasticsearch.
- 2025-09-16 — AWS Network Firewall in VPC (ADR-039) — ingress/egress inspection and threat detection.
- 2026-01-02 — GitHub Actions, drop Concourse (ADR-040) — Modernisation Platform uses GitHub Actions; less self-managed infra.
- 2026-01-02 — Decommission cloud-platform CLI (ADR-041) — other ways exist for the same tasks.
- 2026-01-02 — Modernisation Platform AWS accounts (ADR-042) — avoid single-account limits and blast radius.
- 2026-02-13 — New CIDRs 10.41.0.0/16 and 10.195.0.0/16 (ADR-043) — unique, routable via MoJ Transit Gateway.
- 2026-03-26 — Rename product "Container Platform" (ADR-044) — two platforms running during transition.
- 2026-04-02 — Private EKS endpoint (ADR-045) — security best practice; SSM relay for access.
- 2026-04-02 — ECR for all user images (ADR-046) — scanning, vulnerability blocking, disaster redeploy.
- 2026-04-21 — Karpenter for scaling (ADR-047) — faster, event-driven scaling than cluster autoscaler.
- 2026-06-05 — Per business unit clusters (ADR-048) — reduce noisy neighbour and cross-BU blast radius.
- 2026-06-05 — Cluster accounts for user resources (ADR-049) — balance blast radius and app/resource proximity.

## Rejected or deferred decisions

