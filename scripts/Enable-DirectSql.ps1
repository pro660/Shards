#requires -Version 5.1
param([switch]$SkipShardC)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$settings = Join-Path $repo '.local'
New-Item -ItemType Directory -Path $settings -Force | Out-Null
$credentialsPath = Join-Path $settings 'sql-console.env'

if (-not (Test-Path -LiteralPath $credentialsPath)) {
    $secret = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
    [IO.File]::WriteAllText($credentialsPath, "SQL_CONSOLE_PASSWORD=$secret" + [Environment]::NewLine)
}
$entry = [IO.File]::ReadAllText($credentialsPath).Trim()
if ($entry -cnotmatch '^SQL_CONSOLE_PASSWORD=([a-f0-9]{64})$') {
    throw 'Invalid local SQL console credential file.'
}
$secret = $Matches[1]
$setup = Get-Content -LiteralPath (Join-Path $repo 'db/011-enable-direct-sql.sql') -Raw -Encoding UTF8
$targets = @(
    @{ Service = 'meta-db'; Compose = 'compose.yaml'; Metadata = 'true' }
    @{ Service = 'shard-a'; Compose = 'compose.yaml'; Metadata = 'false' }
    @{ Service = 'shard-b'; Compose = 'compose.yaml'; Metadata = 'false' }
)
if (-not $SkipShardC) {
    $targets += @{ Service = 'shard-c'; Compose = 'compose.shard-c.yaml'; Metadata = 'false' }
}

foreach ($target in $targets) {
    # Pass the generated hexadecimal credential in the SQL input stream.
    $inputSql = "\set direct_password $secret" + [Environment]::NewLine + $setup
    $composeFile = Join-Path $repo $target.Compose
    $connect = @('compose', '--project-directory', $repo, '-f', $composeFile, 'exec', '-T', $target.Service)
    $dbUser = docker @connect printenv POSTGRES_USER
    if ($LASTEXITCODE -ne 0) { throw "Could not find the database user on $($target.Service)." }
    $database = docker @connect printenv POSTGRES_DB
    if ($LASTEXITCODE -ne 0) { throw "Could not find the database name on $($target.Service)." }
    $inputSql | docker @connect psql -X -q -U $dbUser -d $database -v ON_ERROR_STOP=1 -v "is_metadata=$($target.Metadata)"
    if ($LASTEXITCODE -ne 0) { throw "Direct SQL setup failed on $($target.Service)." }
    Write-Output "Configured direct SQL on $($target.Service)."
}
