variable "region" {
  type        = string
  description = "Linode Object Storage region for the PRIMARY backups bucket."
}

variable "label" {
  type        = string
  description = "Globally-unique backups bucket label."
}

# Backup retention (#3152). OFF by default: nothing expires until a person has
# run `just backup-retention-check` against this bucket and it passed (every
# month since the first dump has its monthly/ copy). Switched on by a one-line
# PR in infra/terraform/prod/variables.tf, never by an env override.
variable "retention_expiry_enabled" {
  type        = bool
  default     = false
  description = "Apply the db/ and weekly/ expiry rules to the backups bucket."
}

# The ONLY prefixes an expiry rule may name. monthly/ is deliberately absent
# (kept forever), and so is the empty prefix (the whole bucket: the Arx I
# archive under arx1/ lives here too). `weekly/` and `monthly/` share no
# leading characters with `db/`, so a truncated `db` can never reach them.
variable "retention_rules" {
  type = map(object({
    prefix = string
    days   = number
  }))
  default = {
    "expire-daily-dumps"  = { prefix = "db/", days = 14 }
    "expire-weekly-dumps" = { prefix = "weekly/", days = 56 }
  }
  description = "Expiry rules for the backups bucket, keyed by rule id."

  validation {
    condition     = alltrue([for r in values(var.retention_rules) : contains(["db/", "weekly/"], r.prefix)])
    error_message = "A retention rule may only name the prefix db/ or weekly/ (never monthly/, never the whole bucket)."
  }
  validation {
    condition     = alltrue([for r in values(var.retention_rules) : r.days >= 14])
    error_message = "A retention rule may not expire anything younger than 14 days."
  }
}

# How long a deleted or expired dump stays recoverable as an old version
# (TehomCD, 2026-12-10: 30 days).
variable "retention_noncurrent_days" {
  type        = number
  default     = 30
  description = "Days an old (noncurrent) version of a db/ or weekly/ dump is kept."

  validation {
    condition     = var.retention_noncurrent_days >= 30
    error_message = "Old versions must stay recoverable for at least 30 days."
  }
}
