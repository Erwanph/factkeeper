variable "project" {
  description = "The id of the Google Cloud project. It should hold nothing else."
  type        = string
}

variable "region" {
  description = "Singapore, because the database is there too and the first visitors are in Indonesia."
  type        = string
  default     = "asia-southeast1"
}

variable "web_origin" {
  description = "Where people open the web app. Passkeys belong to this address, so it has to be exact."
  type        = string

  validation {
    condition     = can(regex("^https://[a-z0-9.-]+$", var.web_origin))
    error_message = "Write it like https://factkeeper.vercel.app, without a slash at the end."
  }
}

variable "github_owner_id" {
  description = "gh api users/<owner> --jq .id. A number, because a name can be taken over by others."
  type        = string
}

variable "github_repository_id" {
  description = "gh api repos/<owner>/factkeeper --jq .id"
  type        = string
}

variable "billing_account" {
  description = "gcloud billing accounts list"
  type        = string
}

variable "monthly_budget" {
  description = "In whole units of the currency of the billing account. A mail comes at half of it."
  type        = number
}
