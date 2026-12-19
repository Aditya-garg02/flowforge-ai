[CmdletBinding()]
param(
    [string]$OutputDirectory = "backups",
    [string]$ComposeProject = "flowforge-production",
    [string]$ComposeEnvFile = ".env.production"
)

$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$name = "flowforge-$stamp.dump"
$directory = New-Item -ItemType Directory -Path $OutputDirectory -Force
$target = Join-Path $directory.FullName $name
if (Test-Path -LiteralPath $target) { throw "Backup archive already exists." }
$compose = @("compose", "-p", $ComposeProject, "--env-file", $ComposeEnvFile, "-f", "compose.yaml", "-f", "compose.production.yaml")

docker @compose exec -T db sh -ec 'umask 077; pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/flowforge-backup.dump; pg_restore --list /tmp/flowforge-backup.dump >/dev/null'
docker @compose cp "db:/tmp/flowforge-backup.dump" $target
if ((Get-Item -LiteralPath $target).Length -eq 0) { throw "Backup archive is empty." }
docker @compose exec -T db rm -f /tmp/flowforge-backup.dump
Write-Output "Backup written to $target"
