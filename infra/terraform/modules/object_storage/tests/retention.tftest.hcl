# Which prefixes of the backups bucket expire, with the switch off and on (#3152,
# #2236). Plans only, against a mocked provider: no credential, nothing is made.
#   cd infra/terraform/modules/object_storage && tofu init -backend=false && tofu test
mock_provider "linode" {}

variables {
  region = "us-east"
  label  = "stand-in-backups"
}

run "switch_off_only_recent_expires" {
  command = plan

  assert {
    condition     = linode_object_storage_bucket.backups.lifecycle_rule[*].prefix == tolist(["recent/"])
    error_message = "With the switch off exactly one rule exists, and it is for recent/."
  }
  assert {
    condition = (
      linode_object_storage_bucket.backups.lifecycle_rule[0].expiration[0].days == 3 &&
      linode_object_storage_bucket.backups.lifecycle_rule[0].noncurrent_version_expiration[0].days == 1
    )
    error_message = "A recent/ dump is kept 3 days and its old version 1 day."
  }
}

run "switch_on_all_three_expire" {
  command = plan
  variables {
    retention_expiry_enabled = true
  }

  assert {
    condition     = linode_object_storage_bucket.backups.lifecycle_rule[*].prefix == tolist(["db/", "recent/", "weekly/"])
    error_message = "With the switch on db/, recent/ and weekly/ have a rule, and nothing else."
  }
}

run "a_rule_for_monthly_is_refused" {
  command = plan
  variables {
    retention_rules = { "bad" = { prefix = "monthly/", days = 30 } }
  }
  expect_failures = [var.retention_rules]
}

run "a_rule_for_the_whole_bucket_is_refused" {
  command = plan
  variables {
    retention_rules = { "bad" = { prefix = "", days = 30 } }
  }
  expect_failures = [var.retention_rules]
}
