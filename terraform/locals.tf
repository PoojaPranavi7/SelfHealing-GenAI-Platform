locals {
  # Variable defaults cannot reference locals. cluster_name falls back here.
  cluster_name_default = "genai"
  cluster_name         = coalesce(var.cluster_name, local.cluster_name_default)
}
