# tofu test. It needs no account and no key, because every answer of Google is made up.

mock_provider "google" {
  mock_data "google_project" {
    defaults = { number = "123456789012" }
  }
}

# The provider checks what these look like, even when they are made up.
override_resource {
  target = google_service_account.service
  values = {
    name   = "projects/demo/serviceAccounts/factkeeper-service@demo.iam.gserviceaccount.com"
    email  = "factkeeper-service@demo.iam.gserviceaccount.com"
    member = "serviceAccount:factkeeper-service@demo.iam.gserviceaccount.com"
  }
}

override_resource {
  target = google_service_account.init
  values = {
    name   = "projects/demo/serviceAccounts/factkeeper-init@demo.iam.gserviceaccount.com"
    email  = "factkeeper-init@demo.iam.gserviceaccount.com"
    member = "serviceAccount:factkeeper-init@demo.iam.gserviceaccount.com"
  }
}

override_resource {
  target = google_service_account.deployer
  values = {
    name   = "projects/demo/serviceAccounts/factkeeper-deployer@demo.iam.gserviceaccount.com"
    email  = "factkeeper-deployer@demo.iam.gserviceaccount.com"
    member = "serviceAccount:factkeeper-deployer@demo.iam.gserviceaccount.com"
  }
}

variables {
  project              = "demo"
  web_origin           = "https://factkeeper.example.org"
  github_owner_id      = "1111"
  github_repository_id = "2222"
  billing_account      = "000000-000000-000000"
  monthly_budget       = 5
}

run "it_costs_nothing_while_nobody_asks_and_never_much" {
  assert {
    condition     = google_cloud_run_v2_service.api.template[0].scaling[0].min_instance_count == 0
    error_message = "An instance runs all the time."
  }
  assert {
    condition     = google_cloud_run_v2_service.api.template[0].scaling[0].max_instance_count == 1
    error_message = "This limit is the only thing that stops the bill, and strangers get more."
  }
  assert {
    condition     = google_cloud_run_v2_service.api.template[0].containers[0].resources[0].cpu_idle
    error_message = "The processor is paid for between requests too."
  }
}

run "strangers_may_only_search" {
  assert {
    condition = [
      for one in google_cloud_run_v2_service.api.template[0].containers[0].env :
      one.value if one.name == "FACTKEEPER_OPEN_SCOPES"
    ] == ["recall"]
    error_message = "Somebody without a token can do more than search."
  }
  assert {
    condition = alltrue([
      for one in google_cloud_run_v2_service.api.template[0].containers[0].env :
      one.name != "FACTKEEPER_OPENROUTER_API_KEY"
    ])
    error_message = "Visitors could make the service pay for a language model."
  }
}

run "the_service_never_sees_the_password_of_the_owner" {
  assert {
    condition = [
      for one in google_cloud_run_v2_service.api.template[0].containers[0].env :
      one.value_source[0].secret_key_ref[0].secret if length(one.value_source) > 0
    ] == ["database-service-url"]
    error_message = "The service reads another secret than its own."
  }
  assert {
    condition = (
      google_secret_manager_secret_iam_member.service.secret_id
      == google_secret_manager_secret.this["database-service-url"].id
    )
    error_message = "The account of the service may read a secret that it does not need."
  }
  assert {
    condition = (
      google_cloud_run_v2_service.api.template[0].service_account
      != google_cloud_run_v2_job.init.template[0].template[0].service_account
    )
    error_message = "The service and the job share an account."
  }
}

run "only_the_main_branch_of_this_repository_deploys" {
  assert {
    condition = (
      google_iam_workload_identity_pool_provider.main_branch.attribute_condition
      == "assertion.repository_owner_id == '1111' && assertion.repository_id == '2222' && assertion.ref == 'refs/heads/main'"
    )
    error_message = "Another repository or branch could deploy."
  }
}

run "a_passkey_needs_the_exact_address" {
  command = plan
  variables {
    web_origin = "https://factkeeper.example.org/"
  }
  expect_failures = [var.web_origin]
}
