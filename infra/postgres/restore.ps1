[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)] [string]$Archive,
    [string]$ComposeProject = "flowforge-restore",
    [string]$ComposeEnvFile = ".env.production"
)

$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
if (-not (Test-Path -LiteralPath $Archive -PathType Leaf)) { throw "Backup archive not found: $Archive" }
$compose = @("compose", "-p", $ComposeProject, "--env-file", $ComposeEnvFile, "-f", "compose.yaml", "-f", "compose.production.yaml")
if ($PSCmdlet.ShouldProcess($ComposeProject, "Restore PostgreSQL archive")) {
    docker @compose cp $Archive "db:/tmp/flowforge-restore.dump"
    docker @compose exec -T -u 0 db sh -ec 'chown postgres:postgres /tmp/flowforge-restore.dump; chmod 600 /tmp/flowforge-restore.dump'
    docker @compose exec -T db sh -ec 'pg_restore --exit-on-error --single-transaction --no-owner --no-privileges --role=flowforge_migrator -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/flowforge-restore.dump'
    docker @compose exec -T db rm -f /tmp/flowforge-restore.dump
    Write-Output "Restore completed from $Archive"
}
