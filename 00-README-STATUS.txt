BB-8 FULL PROJECT AUDIT / DEPLOYMENT PACKAGE — PENDING CHATGPT INDEPENDENT REVIEW
Generated: 2026-11-30
Status: AUDIT COMPLETE — NOTHING HERE IS APPROVED FOR FLASHING OR RUNTIME USE.

PACKAGE CONTENTS:
  00-README-STATUS.txt        — this status file
  01-FEATURE-INVENTORY.md     — full feature catalog with code paths, call chains, status,
                                dependencies, config, deployment state, tests, known issues
  02-CANDIDATE-VERSIONS.md    — all branches, commits, worktrees, uncommitted files,
                                backup/pre-deploy directories, firmware candidates, stop-rule evidence
  03-BUILD-RESULTS.md         — firmware build/flash evidence, server compile/unit/live results,
                                real-env run1-4, privacy/round4, ZIP/manifest reconciliation
  04-VERSION-MANIFEST.csv     — candidate artifact hashes and acceptance state
  05-DEPLOY-PLAN.md           — proposed (NOT executed) deployment flow, gates, triggers, rollback
  06-RAW-EVIDENCE-INDEX.md    — exact paths to original logs, JSON dumps, reports, source, configs
  FIRMWARE-AUDIT.md           — raw firmware/hardware audit working paper
  EVIDENCE-AUDIT.md           — raw evidence/tests/config audit working paper

HARD CONSTRAINTS HONORED DURING THIS AUDIT:
  - No firmware flashing, no serial writes, no motor/motion commands, no safety-lock changes.
  - No git commit on main, no push, no merge, no checkout/reset/stash mutation.
  - No production service restarts; no writes to production DBs or production config.
  - All git operations used were read-only (status/log/show/branch/worktree/diff).
  - Secrets/tokens are redacted in all generated reports and manifests.

CURRENT DEPLOYMENT GATE: BLOCKED PENDING REVIEW.
Key blockers retained as evidence, not resolved:
  - R19 latest real production validation: pass=false / passed=0.
  - Older Task Engine false-success terminal state (exit_code=-99 written as succeeded).
  - Real-env run1-4 not fully passed; run4 3/7; camera timeouts and 0-byte frame.
  - No physical motor / estop / impact acceptance evidence.
  - No hardware interlock evidence in configs or guard scripts.
  - Hardcoded API keys in start scripts (values redacted in reports).
  - README redacted ZIP SHA mismatch and 3/14 extracted manifest hash mismatches.
  - Privacy cleanup reports are BLOCKED.

Decision authority: ChatGPT independent review. This package is evidence only.

UPLOAD SANITIZATION RECORD (2026-11-30):
- Original files remain unchanged at: G:\bb8-deploy-pending-review-20261130
- Uploaded files are sanitized copies with identical filenames under branch review/deploy-audit-20261130.
- No plaintext API keys, access tokens, bearer tokens, private keys, passwords, emails or phone numbers were found.
- Sensitive device/network identifiers were replaced as follows:
  1) 03-BUILD-RESULTS.md: device MAC -> <REDACTED_MAC>; ClientID -> <REDACTED_CLIENT_ID>; Wi-Fi SSID -> <REDACTED_WIFI_SSID>.
  2) FIRMWARE-AUDIT.md: device MAC -> <REDACTED_MAC>; ClientID -> <REDACTED_CLIENT_ID>.
  3) EVIDENCE-AUDIT.md: Wi-Fi SSID -> <REDACTED_WIFI_SSID>.
- Original raw identifiers are not included in this upload; they remain only in the local original evidence files.
- Mapping below preserves original evidence SHA-256 and redaction action for each uploaded filename.

ORIGINAL FILE HASHES (SHA-256) AND REDACTION ACTIONS:
00-README-STATUS.txt | 586241DD69F21492C6DE67B88ACB8BCBBAFE54F4B9DAD5CB9F4F851218DDD64F | redaction_record_appended
01-FEATURE-INVENTORY.md | BF386DACC421B3C41DEC0C0AEB34BD8DDC2C7252C2D1C1AA4784B4C29EA44632 | no_change
02-CANDIDATE-VERSIONS.md | E52C170D82C25472FE1E249B15831481438ECE2DFFB62F663B46A6C659BB1254 | no_change
03-BUILD-RESULTS.md | 406D79EF9E7B8E1CB275ED5F8BDD697D6D1E7C13750502DD49EEB2B3E1414379 | device identifiers redacted
04-VERSION-MANIFEST.csv | 10276120E2D8A2AB375244417A7959B66FC04CAC48B34CF43CD25228EC504CE8 | no_change
05-DEPLOY-PLAN.md | 12A20687A81735F8FC4CF9BEBDEE486E6378A02382FAA983E1E0F375F595E38E | no_change
06-RAW-EVIDENCE-INDEX.md | E4E42D6B7F2D66416C718F68C7E342410AD9EFC5B9C9BB7EC8753011E68D6621 | no_change
EVIDENCE-AUDIT.md | 6A857F9FC4F29BA3C3D88E71E25BF52DC99FBE971635F14473B23CCD460B55C8 | wifi ssid redacted
FIRMWARE-AUDIT.md | 05FE04354112C7E89E8E1143506BF5FD95E74181A4F2B79D461CC814783E4797 | device identifiers redacted

Uploaded sanitized SHA-256 values can be verified from the committed git blobs on this branch.