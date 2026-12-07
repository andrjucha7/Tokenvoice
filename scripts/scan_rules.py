"""What scripts/scan_export.py refuses in the public export (S30). Add a rule here, and a planted case
in tests/test_public_export.py."""

import re

# Secret files, matched by name and never read.
SECRET_FILES = (".env", ".env.*", "_dev_keys.py", "*.pem", "*.p12", "*.p8", "*.key", "*.keychain", "*.keychain-db",
                "*.mobileprovision", "id_rsa*", "id_ed25519*", "id_ecdsa*", "*ed25519*.hex", "credentials*.json",
                ".netrc", ".pypirc", ".npmrc")
SECRET_DIRS = ("tests/fixtures/entitlement/",)  # the old entitlement test keys (removed by S32)
SECRET_PATHS = (".claude/settings.local.json",)

# Secrets inside text files: (rule name, pattern).
CONTENT_RULES = (
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----")),
    ("AWS access key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("Polar token", re.compile(r"\bpolar_(oat|pat|at|rt|whs|cs)_[A-Za-z0-9]{16,}")),
    ("Stripe key", re.compile(r"\b[sr]k_live_[0-9A-Za-z]{16,}")),
    ("API key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("secret assignment", re.compile(
        r"(?i)[A-Z0-9_]*(SECRET|PRIVATE_?KEY|SIGNING_?KEY|API_?KEY|TOKEN|PASSWORD)[A-Z0-9_]*['\"]?\s*[:=]\s*"
        r"['\"][A-Za-z0-9+/=_-]{24,}['\"]")),
)

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z][A-Za-z0-9-]*(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
PUBLIC_EMAILS = re.compile(r"(?i)^([0-9]+\+)?[A-Za-z0-9-]+@users\.noreply\.github\.com$|^noreply@(github|anthropic)\.com$"
                           r"|^git@github\.com$")  # the user part of GitHub's SSH URLs
# Email addresses inside third-party texts we ship unchanged.
ALLOWED_EMAILS = {"peter.hull@oikoi.com"}  # assets/fonts/OFL-VT323.txt, the VT323 font's licence
