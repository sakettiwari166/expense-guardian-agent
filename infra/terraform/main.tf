terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.40"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  required_apis = toset([
    "aiplatform.googleapis.com",
    "secretmanager.googleapis.com",
    "cloudtrace.googleapis.com",
    "dlp.googleapis.com",
    "run.googleapis.com",
    "artifactregistry.googleapis.com",
  ])
}

resource "google_project_service" "apis" {
  for_each           = local.required_apis
  service            = each.value
  disable_on_destroy = false
}

resource "google_service_account" "agent_runtime_sa" {
  account_id   = "${var.app_name}-sa"
  display_name = "Expense Guardian Agent Runtime Service Account"
}

resource "google_project_iam_member" "sa_roles" {
  for_each = toset([
    "roles/aiplatform.user",
    "roles/secretmanager.secretAccessor",
    "roles/cloudtrace.agent",
    "roles/dlp.user",
    "roles/logging.logWriter",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.agent_runtime_sa.email}"
}

resource "google_secret_manager_secret" "gemini_api_key" {
  secret_id = "google-api-key"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_artifact_registry_repository" "agent_repo" {
  location      = var.region
  repository_id = var.app_name
  format        = "DOCKER"
  description   = "Container images for Expense Guardian Agent."
  depends_on    = [google_project_service.apis]
}

resource "google_cloud_run_v2_service" "agent_service" {
  name     = var.app_name
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.agent_runtime_sa.email

    containers {
      image = "${var.region}-docker.pkg.dev/${var.project_id}/${var.app_name}/agent:${var.image_tag}"

      env {
        name  = "ENVIRONMENT"
        value = var.environment
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.region
      }
      env {
        name  = "USE_SECRET_MANAGER"
        value = "True"
      }
      env {
        name  = "USE_CLOUD_DLP"
        value = "True"
      }
      env {
        name = "GOOGLE_API_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.gemini_api_key.secret_id
            version = "latest"
          }
        }
      }
    }
  }

  depends_on = [google_project_service.apis, google_artifact_registry_repository.agent_repo]
}
