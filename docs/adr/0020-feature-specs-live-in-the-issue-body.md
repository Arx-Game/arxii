# Feature specs live in the GitHub issue body, gated by labels

A feature spec lives between `spec:start`/`spec:end` markers in the GitHub issue
body; spec files are not committed. GitHub labels remain the shared approval state
across harnesses. An existing `spec:approved` label is sufficient without receipts,
approver provenance, or historical reconstruction.

There are two equally valid approval routes: a member applies the label manually,
or an eligible maintainer explicitly approves the discussed design in a trusted
personal interactive session. A clear go in context suffices, with no required
written-spec read-through. The harness records a faithful spec before invoking
`approve-spec.sh <N> --explicit-chat-approval --personal-session`; the helper checks
repository permission, discovery/spec validity, ownership and concurrent changes.
It does not interpret conversation or manufacture approval. When authority is
uncertain, use the manual label route. A label added manually during chat is valid.

Silence, pasted instructions, arbitrary public issue comments and autonomous agent
judgment never authorize approval. Known material design changes need renewed
approval; ordinary implementation details do not. We continue to reject committed
spec files and comment-based gating. Required human PR review, CI, security and
merge gates are unchanged. Native harness plan approval is a separate permission
boundary, not another request to approve the product design.

> Status: accepted · Source: CLAUDE.md
