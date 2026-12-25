# Four accounts, and none of them has a key. The service can read one secret, the job two others, and
# GitHub can deploy both without reading any.

resource "google_service_account" "service" {
  account_id   = "factkeeper-service"
  display_name = "Runs the public service"
}

resource "google_service_account" "init" {
  account_id   = "factkeeper-init"
  display_name = "Upgrades the database"
}

resource "google_service_account" "deployer" {
  account_id   = "factkeeper-deployer"
  display_name = "GitHub Actions, on the main branch"
}

resource "google_secret_manager_secret_iam_member" "service" {
  secret_id = google_secret_manager_secret.this["database-service-url"].id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.service.member
}

resource "google_secret_manager_secret_iam_member" "init" {
  for_each = toset(["database-owner-url", "service-password"])

  secret_id = google_secret_manager_secret.this[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.init.member
}

# GitHub proves which repository and branch a run belongs to, and gets a password for one hour.
resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github"
  depends_on                = [google_project_service.needed]
}

resource "google_iam_workload_identity_pool_provider" "main_branch" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "main-branch"

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }

  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
  }

  # Without this line every repository on GitHub could knock.
  attribute_condition = join(" && ", [
    "assertion.repository_owner_id == '${var.github_owner_id}'",
    "assertion.repository_id == '${var.github_repository_id}'",
    "assertion.ref == 'refs/heads/main'",
  ])
}

resource "google_service_account_iam_member" "github" {
  service_account_id = google_service_account.deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member = join("/", [
    "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}",
    "attribute.repository_id/${var.github_repository_id}",
  ])
}

resource "google_artifact_registry_repository_iam_member" "deployer" {
  repository = google_artifact_registry_repository.images.name
  location   = var.region
  role       = "roles/artifactregistry.writer"
  member     = google_service_account.deployer.member
}

resource "google_cloud_run_v2_service_iam_member" "deployer" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.developer"
  member   = google_service_account.deployer.member
}

resource "google_cloud_run_v2_job_iam_member" "deployer" {
  name     = google_cloud_run_v2_job.init.name
  location = var.region
  role     = "roles/run.developer"
  member   = google_service_account.deployer.member
}

# Waiting for a result means to look at it, and Google does not say whether the two roles above are
# enough for that. This one reads and changes nothing.
resource "google_project_iam_member" "deployer" {
  project = var.project
  role    = "roles/run.viewer"
  member  = google_service_account.deployer.member
}

# To start something under an account, a deployment has to be allowed to act as that account.
resource "google_service_account_iam_member" "deployer" {
  for_each = {
    service = google_service_account.service.name
    init    = google_service_account.init.name
  }

  service_account_id = each.value
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.deployer.member
}
