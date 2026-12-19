$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$examplePath = Join-Path $projectRoot '.env.example'
$envPath = Join-Path $projectRoot '.env'

function New-DevPassword {
    $randomBytes = [byte[]]::new(32)
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($randomBytes)
        return [BitConverter]::ToString($randomBytes).Replace('-', '').ToLowerInvariant()
    } finally {
        $generator.Dispose()
    }
}

if (Test-Path -LiteralPath $envPath) {
    $current = Get-Content -LiteralPath $envPath -Raw
    if ($current -notmatch '(?m)^VAULT_KEYS\s*=' -and $current -notmatch '(?m)^VAULT_PRIMARY_KEY\s*=') {
        $vault = @{ local = New-DevPassword } | ConvertTo-Json -Compress
        [IO.File]::AppendAllText($envPath, "`r`nVAULT_KEYS='$vault'`r`nVAULT_PRIMARY_KEY=local`r`n", [Text.UTF8Encoding]::new($false))
        Write-Output 'Added a random development vault key to the existing .env file.'
    }
    Write-Output 'Using the existing .env file.'
    return
}

$contents = (Get-Content -LiteralPath $examplePath -Raw).Replace('POSTGRES_PASSWORD=', "POSTGRES_PASSWORD=$(New-DevPassword)")
$contents = $contents.Replace('REDIS_PASSWORD=', "REDIS_PASSWORD=$(New-DevPassword)")
$vault = @{ local = New-DevPassword } | ConvertTo-Json -Compress
$contents = $contents.Replace('VAULT_KEYS=', "VAULT_KEYS='$vault'").Replace('VAULT_PRIMARY_KEY=', 'VAULT_PRIMARY_KEY=local')
$stream = [IO.File]::Open($envPath, [IO.FileMode]::CreateNew)
try {
    $writer = [IO.StreamWriter]::new($stream, [Text.UTF8Encoding]::new($false))
    try { $writer.Write($contents) } finally { $writer.Dispose() }
} finally {
    $stream.Dispose()
}
Write-Output 'Created .env with random local PostgreSQL, Redis, and vault credentials.'
