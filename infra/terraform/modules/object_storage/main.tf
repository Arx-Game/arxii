# PRIMARY backups bucket (Linode). Versioning IS implemented — the backstop
# against accidental overwrite/delete via the on-box writer key. For db/ and
# weekly/ that backstop lasts 30 days once retention is on (#3152): an old
# version is deleted 30 days after it stops being current. For recent/, whose day
# already has a dump in db/, it always lasts 1 day. monthly/ has no
# rule, so its old versions are kept forever. prevent_destroy: this IS the
# plan's stateful set.
#
# RETENTION (#3152): the lifecycle rules below are the ONLY thing that deletes
# a dump. Terraform owns them alone: with versioning set, every refresh reads
# the bucket's lifecycle back, so a rule added anywhere else is removed on the
# next apply. One rule per prefix, each with an explicit id; a rule carries
# expiration { days } and noncurrent_version_expiration and nothing else (S3
# rejects expired_object_delete_marker beside days, which would fail the apply).
# Rules exist only while versioning is on: without versioning an expiry is final.
#
# KNOWN GAP (tracked in #2236): Object Lock is NOT implemented. The pinned
# linode provider (~> 2.20) exposes no Object Lock argument on this resource
# (confirmed against the provider schema/docs at the pinned version — no
# `object_lock` block exists), so there is nothing to wire without fabricating
# a resource the provider doesn't support. Compensating posture until a
# provider adds support: the on-box writer key is bucket-scoped (cannot reach
# any other bucket or account), and the R2 offsite copy (r2_offsite module)
# is a second, independent copy under a SEPARATE credential/provider/account
# — a compromise of the Linode writer key cannot touch the R2 copy. See
# infra/README.md "Known gap: Object Lock".

resource "linode_object_storage_bucket" "backups" {
  region = var.region
  label  = var.label

  versioning = true

  dynamic "lifecycle_rule" {
    # The switch governs db/ and weekly/. recent/ always has its rule: it holds
    # only later dumps of a day whose first dump is in db/ (#2236), and without a
    # rule three full dumps a day would be kept forever.
    for_each = {
      for id, rule in var.retention_rules : id => rule
      if var.retention_expiry_enabled || rule.prefix == "recent/"
    }
    content {
      id      = lifecycle_rule.key
      prefix  = lifecycle_rule.value.prefix
      enabled = true

      expiration {
        days = lifecycle_rule.value.days
      }

      noncurrent_version_expiration {
        days = coalesce(lifecycle_rule.value.noncurrent_days, var.retention_noncurrent_days)
      }
    }
  }

  lifecycle {
    prevent_destroy = true
  }
}

# Backup WRITER key — used on-box by the backup job. NOT delete-incapable
# (Linode has no write-but-not-delete scope); Object Lock above is the
# backstop. Bucket-scoped only.
resource "linode_object_storage_key" "backup_writer" {
  label = "${var.label}-writer"
  bucket_access {
    bucket_name = linode_object_storage_bucket.backups.label
    region      = var.region
    permissions = "read_write"
  }
}

# READ-ONLY dev key (§4.9) — lets devs pull backups locally; cannot write or
# delete; cannot reach any other bucket.
resource "linode_object_storage_key" "dev_reader" {
  label = "${var.label}-dev-ro"
  bucket_access {
    bucket_name = linode_object_storage_bucket.backups.label
    region      = var.region
    permissions = "read_only"
  }
}
