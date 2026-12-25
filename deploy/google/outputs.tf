output "api_url" {
  description = "FACTKEEPER_API_URL of the web app at Vercel."
  value       = "https://${local.host}"
}

output "github_variables" {
  description = "Variables of the environment \"production\" at GitHub. None of them is a secret."
  value = {
    GOOGLE_PROJECT  = var.project
    GOOGLE_REGION   = var.region
    GOOGLE_PROVIDER = google_iam_workload_identity_pool_provider.main_branch.name
    GOOGLE_ACCOUNT  = google_service_account.deployer.email
  }
}
