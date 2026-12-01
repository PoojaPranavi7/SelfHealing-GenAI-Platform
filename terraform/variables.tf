variable "project" {
  type        = string
  description = "GCP project id. Supplied at apply time; not hardcoded."
}

variable "region" {
  type        = string
  description = "Region for the regional GKE Autopilot cluster."
}

variable "cluster_name" {
  type        = string
  description = "GKE cluster name. Null uses local.cluster_name_default."
  default     = null
  nullable    = true
}
