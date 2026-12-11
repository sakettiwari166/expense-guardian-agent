variable "project_id" {
  type        = string
  description = "Google Cloud project ID for deploying Expense Guardian Agent."
}

variable "region" {
  type        = string
  default     = "us-central1"
  description = "Google Cloud region for Artifact Registry and Cloud Run."
}

variable "app_name" {
  type        = string
  default     = "expense-guardian-agent"
  description = "Base name for provisioned resources."
}

variable "environment" {
  type        = string
  default     = "staging"
  description = "Deployment environment label (dev, staging, prod)."
}

variable "image_tag" {
  type        = string
  default     = "latest"
  description = "Docker image tag built by CI/CD."
}
