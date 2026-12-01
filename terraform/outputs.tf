output "cluster_name" {
  description = "GKE cluster name."
  value       = google_container_cluster.genai.name
}

output "endpoint" {
  description = "GKE cluster API endpoint."
  value       = google_container_cluster.genai.endpoint
  sensitive   = true
}

output "genai_gateway_service_account_email" {
  description = "Google service account email for the gateway."
  value       = google_service_account.genai_gateway.email
}
