variable "region" {
  type        = string
  description = "Linode Object Storage region for the PRIMARY backups bucket."
}

variable "label" {
  type        = string
  description = "Globally-unique backups bucket label."
}

# Backup retention (#3152) for db/ and weekly/. OFF by default: neither expires
# until a person has run `just backup-retention-check` against this bucket and it
# passed (every month since the first dump has its monthly/ copy). Switched on by
# a one-line PR in infra/terraform/prod/variables.tf, never by an env override.
# recent/ does not wait for this switch: its rule is always there (#2236).
variable "retention_expiry_enabled" {
  type        = bool
  default     = false
  description = "Also expire db/ and weekly/ in the backups bucket. recent/ always expires."
}

# The ONLY prefixes an expiry rule may name. monthly/ is deliberately absent
# (kept forever), and so is the empty prefix (the whole bucket: the Arx I
# archive under arx1/ lives here too). `weekly/` and `monthly/` share no
# leading characters with `db/`, so a truncated `db` can never reach them.
#
# recent/ (#2236) holds the later dumps of a day whose first dump is in db/. It
# is there to lose hours of play instead of a day, so it is kept for 3 days and
# an old version of it for 1 day: at the 30 days the others get, three extra
# dumps a day would outnumber every kept dump in the bucket.
variable "retention_rules" {
  type = map(object({
    prefix          = string
    days            = number
    noncurrent_days = optional(number) # unset: retention_noncurrent_days
  }))
  default = {
    "expire-daily-dumps"  = { prefix = "db/", days = 14 }
    "expire-recent-dumps" = { prefix = "recent/", days = 3, noncurrent_days = 1 }
    "expire-weekly-dumps" = { prefix = "weekly/", days = 56 }
  }
  description = "Expiry rules for the backups bucket, keyed by rule id."

  validation {
    condition     = alltrue([for r in values(var.retention_rules) : contains(["db/", "recent/", "weekly/"], r.prefix)])
    error_message = "A retention rule may only name the prefix db/, recent/ or weekly/ (never monthly/, never the whole bucket)."
  }
  validation {
    condition     = alltrue([for r in values(var.retention_rules) : r.days >= (r.prefix == "recent/" ? 3 : 14)])
    error_message = "A retention rule may not expire anything younger than 14 days (3 days for recent/)."
  }
  validation {
    condition     = alltrue([for r in values(var.retention_rules) : r.noncurrent_days == null || r.prefix == "recent/"])
    error_message = "Only recent/ may shorten how long an old version is kept."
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
