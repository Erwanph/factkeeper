# The public demo: one service, one job that upgrades the database, and nothing that runs while
# nobody asks. The database is at Neon and the web app at Vercel. deploy/README.md has the steps.

locals {
  service = "factkeeper-api"
  # Cloud Run gives a service this address before it exists, so the service can be told its own.
  host  = "${local.service}-${data.google_project.this.number}.${var.region}.run.app"
  image = "us-docker.pkg.dev/cloudrun/container/hello" # until the first deployment replaces it
}

data "google_project" "this" {
  project_id = var.project
}

resource "google_project_service" "needed" {
  for_each = toset([
    "artifactregistry", "billingbudgets", "iam", "iamcredentials", "run", "secretmanager", "sts",
  ])

  service            = "${each.value}.googleapis.com"
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  repository_id = "factkeeper"
  location      = var.region
  format        = "DOCKER"
  depends_on    = [google_project_service.needed]

  # Half a gigabyte is free. One image takes 250 MB, and two versions share most of it.
  cleanup_policies {
    id     = "keep-the-last-two"
    action = "KEEP"
    most_recent_versions {
      keep_count = 2
    }
  }
  cleanup_policies {
    id     = "delete-the-others"
    action = "DELETE"
    condition {
      tag_state = "ANY"
    }
  }
}

# Only the names are made here. A person adds the values, so none of them is ever in the state file.
resource "google_secret_manager_secret" "this" {
  for_each = toset(["database-owner-url", "database-service-url", "service-password"])

  secret_id  = each.value
  depends_on = [google_project_service.needed]

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_cloud_run_v2_service" "api" {
  name                = local.service
  location            = var.region
  deletion_protection = false
  # Everybody may ask. What they may ask for is decided below, by FACTKEEPER_OPEN_SCOPES.
  invoker_iam_disabled = true
  depends_on           = [google_secret_manager_secret_iam_member.service]

  template {
    service_account                  = google_service_account.service.email
    timeout                          = "60s"
    max_instance_request_concurrency = 20

    # Never more than one, so nobody can make this expensive. The limit for strangers is counted in
    # the memory of an instance, and with a second one they would get twice as much.
    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }

    containers {
      image = local.image

      ports {
        container_port = 8100
      }

      resources {
        limits            = { cpu = "1", memory = "1Gi" }
        cpu_idle          = true # pay for requests, and not for waiting
        startup_cpu_boost = true
      }

      dynamic "env" {
        for_each = {
          FACTKEEPER_PUBLIC_URL      = "https://${local.host}"
          FACTKEEPER_WEB_ORIGIN      = var.web_origin
          FACTKEEPER_OPEN_SCOPES     = "recall"
          FACTKEEPER_OPEN_PER_MINUTE = "120"
          # Google does not say under which name its health checks come. This list protects a service
          # on somebody's own machine, and requests from other web pages are refused all the same.
          FACTKEEPER_ALLOWED_HOSTS = "*"
        }
        content {
          name  = env.key
          value = env.value
        }
      }

      env {
        name = "FACTKEEPER_DATABASE_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.this["database-service-url"].secret_id
            version = "latest"
          }
        }
      }

      # A version that cannot reach its database, or that needs newer tables, gets no visitors.
      startup_probe {
        period_seconds    = 5
        timeout_seconds   = 4
        failure_threshold = 12
        http_get {
          path = "/health/ready"
        }
      }

      liveness_probe {
        http_get {
          path = "/health/live"
        }
      }
    }
  }

  # .github/workflows/deploy.yml decides which image runs and who sees it.
  lifecycle {
    ignore_changes = [client, client_version, template[0].containers[0].image, traffic]
  }
}

# Upgrades the tables as their owner, and invites the first person. The service has another account
# and another role in the database, which own nothing. See docs/adr/0009-signed-decisions.md.
resource "google_cloud_run_v2_job" "init" {
  name                = "factkeeper-init"
  location            = var.region
  deletion_protection = false
  depends_on          = [google_secret_manager_secret_iam_member.init]

  template {
    template {
      service_account = google_service_account.init.email
      max_retries     = 0
      timeout         = "300s"

      containers {
        image   = local.image
        command = ["factkeeper"]
        args    = ["init"]

        resources {
          limits = { cpu = "1", memory = "1Gi" }
        }

        env {
          name  = "FACTKEEPER_WEB_ORIGIN" # for the link in an invitation
          value = var.web_origin
        }

        dynamic "env" {
          for_each = {
            FACTKEEPER_DATABASE_URL     = "database-owner-url"
            FACTKEEPER_SERVICE_PASSWORD = "service-password" # a name and not a value, gitleaks:allow
          }
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = google_secret_manager_secret.this[env.value].secret_id
                version = "latest"
              }
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [client, client_version, template[0].template[0].containers[0].image]
  }
}

# This sends mail and stops nothing. What limits the bill is that only one instance may run.
resource "google_billing_budget" "monthly" {
  billing_account = var.billing_account
  display_name    = "Factkeeper"
  depends_on      = [google_project_service.needed]

  budget_filter {
    projects = ["projects/${data.google_project.this.number}"]
  }

  amount {
    specified_amount {
      units = tostring(var.monthly_budget)
    }
  }

  dynamic "threshold_rules" {
    for_each = [0.5, 0.9, 1.0]
    content {
      threshold_percent = threshold_rules.value
    }
  }
}
