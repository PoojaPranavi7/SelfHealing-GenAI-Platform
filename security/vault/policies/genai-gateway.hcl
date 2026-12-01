# Read-only access for the genai-gateway Kubernetes auth role.
# KV v2 data paths only. No service-account JSON is stored in Git.

path "secret/data/genai/vertex" {
  capabilities = ["read"]
}

path "secret/data/genai/postgres" {
  capabilities = ["read"]
}

path "secret/data/genai/redis" {
  capabilities = ["read"]
}

path "secret/data/genai/pagerduty" {
  capabilities = ["read"]
}
