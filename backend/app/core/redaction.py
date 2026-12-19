import re

KEYS = {
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "set_cookie",
    "access_token",
    "refresh_token",
    "client_secret",
    "signing_secret",
    "private_key",
    "credential_value",
}
PATTERN = re.compile(
    r"(?i)(\bbearer\s+)[^\s\"',;]+|"
    r"((?:password|passwd|secret|token|api[_-]?key|authorization)[\"']?\s*[:=]\s*[\"']?(?:bearer\s+)?)[^\s\"',;}]+|"
    r"(?:ffk_[A-Za-z0-9_-]{43}|sk-(?:proj-)?[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{12,}|"
    r"https?://[^\s/]+:[^\s@]+@[^\s/]+|https://hooks\.slack\.com/services/[^\s\"']+|"
    r"https://discord\.com/api/webhooks/[^\s\"']+)"
)
COOKIE_HEADER = re.compile(r"(?i)(\b(?:set[-_]cookie|cookie)[\"']?\s*[:=]\s*)[^\r\n]+")


def text(value: str, exact=()) -> str:
    for secret in exact:
        if secret:
            value = value.replace(secret, "[redacted]")
    value = COOKIE_HEADER.sub(lambda match: match.group(1) + "[redacted]", value)
    return PATTERN.sub(lambda match: (match.group(1) or match.group(2) or "") + "[redacted]", value)


def clean(value, exact=()):
    if isinstance(value, dict):
        return {
            text(key, exact): "[redacted]"
            if key.lower().replace("-", "_") in KEYS
            else clean(child, exact)
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [clean(child, exact) for child in value]
    return text(value, exact) if isinstance(value, str) else value


def strings(value, exact=()):
    if isinstance(value, dict):
        return {text(key, exact): strings(child, exact) for key, child in value.items()}
    if isinstance(value, list):
        return [strings(child, exact) for child in value]
    return text(value, exact) if isinstance(value, str) else value
