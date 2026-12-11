output "service_account_email" {
  value       = google_service_account.agent_runtime_sa.email
  description = "Least-privilege runtime service account email."
}

output "artifact_registry_repo" {
  value       = google_artifact_registry_repository.agent_repo.name
  description = "Docker repository for agent container images."
}

output "cloud_run_service_url" {
  value       = google_cloud_run_v2_service.agent_service.uri
  description = "HTTPS endpoint of the deployed Expense Guardian service."
}
