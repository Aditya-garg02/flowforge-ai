[CmdletBinding()]
param([string]$OutputPath = '.env.production-verification')

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$target = Join-Path $repo $OutputPath
if ($OutputPath -notmatch '^\.env\.[a-zA-Z0-9.-]+$' -or $OutputPath.EndsWith('.example')) {
    throw 'Choose an ignored .env.* filename in the repository root.'
}
if (Test-Path -LiteralPath $target) {
    throw 'The verification environment already exists.'
}
if (-not (Test-Path -LiteralPath (Join-Path $repo '.flowforge-runtime/production-tls'))) {
    & (Join-Path $PSScriptRoot 'Initialize-ProductionVerificationTls.ps1')
}

$values = @{
    FLOWFORGE_DOMAIN = 'localhost'
    FLOWFORGE_TLS_CERT_DIR = '.flowforge-runtime/production-tls'
    ALLOWED_ORIGINS = '["https://localhost:18444"]'
    FLOWFORGE_BIND_IP = '127.0.0.1'
    FLOWFORGE_HTTP_PORT = '18081'
    FLOWFORGE_HTTPS_PORT = '18444'
    FLOWFORGE_INGRESS_SUBNET = '172.30.97.0/28'
    FLOWFORGE_INGRESS_DYNAMIC_RANGE = '172.30.97.0/29'
    FLOWFORGE_PROXY_IP = '172.30.97.10'
    REGISTRATION_ENABLED = 'true'
    VAULT_PRIMARY_KEY = 'verification'
}
function New-RandomSecret {
    return [Convert]::ToHexString([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
}
foreach ($name in @('POSTGRES_BOOTSTRAP_PASSWORD', 'POSTGRES_MIGRATOR_PASSWORD', 'POSTGRES_PASSWORD', 'REDIS_PASSWORD')) {
    $values[$name] = New-RandomSecret
}
$values['VAULT_KEYS'] = "'{`"verification`":`"$(New-RandomSecret)`"}'"
$template = Get-Content -LiteralPath (Join-Path $repo '.env.production.example')
$lines = foreach ($line in $template) {
    $name = ($line -split '=', 2)[0]
    if ($values.ContainsKey($name)) { "$name=$($values[$name])"; $values.Remove($name) } else { $line }
}
$lines += foreach ($name in $values.Keys) { "$name=$($values[$name])" }
$stream = [IO.File]::Open($target, [IO.FileMode]::CreateNew)
try {
    $writer = [IO.StreamWriter]::new($stream, [Text.UTF8Encoding]::new($false))
    try { $writer.WriteLine(($lines -join "`n")) } finally { $writer.Dispose() }
} finally { $stream.Dispose() }
Write-Output 'Created an ignored loopback production verification environment with fresh random secrets.'
