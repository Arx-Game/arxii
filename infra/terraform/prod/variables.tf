# Secrets: no defaults, sensitive, supplied via TF_VAR_* env (operator/CI),
# never committed, never on the prod box.
variable "linode_token" {
  type      = string
  sensitive = true
}
variable "cloudflare_api_token" {
  type      = string
  sensitive = true
}
variable "cloudflare_account_id" {
  type = string
}

variable "region" {
  type    = string
  default = "us-east"
}
variable "instance_type" {
  type    = string
  default = "g6-standard-2"
}
variable "instance_label" {
  type    = string
  default = "arxii-prod"
}
variable "authorized_keys" {
  type        = list(string)
  description = "Initial SSH public keys (ssh_hardening later disables root/password)."
}

variable "domain" {
  type = string
}
variable "web_hostname" {
  type    = string
  default = "play"
}
variable "telnet_hostname" {
  type    = string
  default = "telnet"
}
variable "archive_hostname" {
  type    = string
  default = "archive"
}
variable "tls_telnet_port" {
  type    = number
  default = 4003
}

variable "ssh_admin_cidrs" {
  type        = list(string)
  default     = ["0.0.0.0/0", "::/0"]
  description = "OPERATOR DECISION (README checklist): SSH source allowlist; defaults open."
}

# Despite its name, this is the BACKUPS bucket, not the Terraform state bucket
# (that one is TF_STATE_BUCKET, made by terraform/bootstrap). standup.sh's
# preflight refuses to run if the two names are equal (#3152).
variable "state_bucket_label" {
  type        = string
  description = "Primary backups bucket label (globally unique)."
}
variable "r2_bucket_name" {
  type = string
}

variable "dmarc_policy" {
  type    = string
  default = "none"
}
variable "dmarc_rua" {
  type    = string
  default = ""
}
variable "resend_records" {
  type = list(object({
    type     = string
    name     = string
    value    = string
    priority = optional(number)
  }))
  default = []
}

# Backup retention switches (#3152). They govern db/ (the first dump of each day)
# and weekly/. The extra dumps of a day, under recent/, expire after 3 days in
# both buckets whatever these say (#2236), so they never add up.
# Both OFF. Switch each on with a one-line PR that changes its default, and only
# in this order:
#   1. backup_retention_expiry_enabled: after `just backup-retention-check`
#      passes against the Linode bucket.
#   2. backup_retention_r2_enabled: at least 30 days after step 1, after the
#      same check passes against the R2 bucket. R2 has no versioning, so an R2
#      expiry cannot be undone; Linode's 30 days of old versions cover step 1.
# See infra/README.md "Backup retention".
variable "backup_retention_expiry_enabled" {
  type        = bool
  default     = false
  description = "Also expire db/ and weekly/ in the Linode backups bucket. recent/ always expires."
}

variable "backup_retention_r2_enabled" {
  type        = bool
  default     = false
  description = "Also expire db/ and weekly/ in the R2 bucket. recent/ always expires."
}
