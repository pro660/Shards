#requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('shard-a', 'shard-c')]
    [string]$Service,

    [ValidateRange(4, 1800)]
    [int]$DurationSeconds = 600,

    [ValidateRange(1, 15)]
    [int]$IntervalSeconds = 2,

    [string]$OutputPath
)

$ErrorActionPreference = 'Stop'
$containers = @(docker ps --filter "label=com.docker.compose.service=$Service" --format '{{.ID}}')
if ($LASTEXITCODE -ne 0 -or $containers.Count -ne 1) {
    throw "Expected exactly one running Compose container for $Service."
}

if (-not $OutputPath) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $OutputPath = Join-Path (Get-Location).Path "$Service-resources-$stamp.csv"
}
$destination = [IO.Path]::GetFullPath($OutputPath)
if (Test-Path -LiteralPath $destination) { throw "File already exists: $destination" }
$null = New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force

Write-Output "Collecting $Service on $env:COMPUTERNAME. Output: $destination"
$culture = [Globalization.CultureInfo]::InvariantCulture
$timer = [Diagnostics.Stopwatch]::StartNew()
while ($timer.Elapsed.TotalSeconds -lt $DurationSeconds) {
    $started = $timer.Elapsed.TotalMilliseconds
    $rawStats = docker stats --no-stream --format '{{json .}}' $containers[0]
    if ($LASTEXITCODE -ne 0 -or -not $rawStats) { throw "Could not sample $Service." }
    $stats = $rawStats | ConvertFrom-Json
    $cpu = Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter "Name='_Total'"
    $disk = Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk -Filter "Name='_Total'"
    if (-not $cpu -or -not $disk) { throw 'Windows CPU or disk counters are unavailable.' }

    # BlockIO is a cumulative read/write byte pair, kept as reported by Docker.
    # Disk busy time is a Windows host counter and is separate from the container's I/O bytes.
    [pscustomobject][ordered]@{
        sampled_at_utc = [DateTime]::UtcNow.ToString('o', $culture)
        service = $Service
        container_id = $containers[0]
        container_cpu_percent = [double]::Parse($stats.CPUPerc.TrimEnd('%'), $culture)
        container_block_io = $stats.BlockIO
        host_cpu_percent = $cpu.PercentProcessorTime
        host_disk_busy_percent = [math]::Max(0, [math]::Min(100, 100 - [int]$disk.PercentIdleTime))
        host_disk_read_bytes_per_second = $disk.DiskReadBytesPersec
        host_disk_write_bytes_per_second = $disk.DiskWriteBytesPersec
    } | Export-Csv -LiteralPath $destination -NoTypeInformation -Encoding UTF8 -Append

    $remaining = $IntervalSeconds * 1000 - ($timer.Elapsed.TotalMilliseconds - $started)
    if ($remaining -gt 0) { Start-Sleep -Milliseconds ([int]$remaining) }
}

Write-Output "Resource recording complete: $destination"
