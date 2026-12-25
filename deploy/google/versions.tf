terraform {
  required_version = ">= 1.11"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
  }

  # The bucket is named on the command line: tofu init -backend-config="bucket=..."
  backend "gcs" {
    prefix = "factkeeper"
  }
}

provider "google" {
  project = var.project
  region  = var.region
  # The interface for budgets wants to know which project asks, when a person runs this.
  billing_project       = var.project
  user_project_override = true
}
