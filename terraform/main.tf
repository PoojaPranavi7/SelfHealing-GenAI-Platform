provider "google" {
  project = var.project
  region  = var.region
}

# Autopilot, not a Standard cluster with one GPU node pool. Autopilot is the
# minimal cluster: GKE runs the system and gateway nodes, and it adds a GPU
# node when a pod requests nvidia.com/gpu. A lone GPU pool is tainted
# nvidia.com/gpu=present:NoSchedule, so the gateway could not schedule there.
resource "google_container_cluster" "genai" {
  name     = local.cluster_name
  location = var.region
  project  = var.project

  enable_autopilot    = true
  deletion_protection = true

  release_channel {
    channel = "REGULAR"
  }

  ip_allocation_policy {}

  workload_identity_config {
    workload_pool = "${var.project}.svc.id.goog"
  }
}

resource "google_service_account" "genai_gateway" {
  account_id   = "genai-gateway"
  display_name = "genai-gateway"
  project      = var.project
}

resource "google_project_iam_member" "genai_gateway_aiplatform_user" {
  project = var.project
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_service_account.genai_gateway.email}"
}

# Kubernetes service account genai/genai-gateway. No JSON key is created.
resource "google_service_account_iam_binding" "genai_gateway_workload_identity" {
  service_account_id = google_service_account.genai_gateway.name
  role               = "roles/iam.workloadIdentityUser"
  members = [
    "serviceAccount:${var.project}.svc.id.goog[genai/genai-gateway]",
  ]
}
