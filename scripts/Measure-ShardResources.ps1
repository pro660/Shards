
#requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('meta-db', 'shard-a', 'shard-b', 'shard-c')]
    [string[]]$Service,

    [string]$Project,

    [ValidateRange(4, 1800)]
    [int]$DurationSeconds = 600,

    [ValidateRange(1, 15)]
    [int]$IntervalSeconds = 2,

    [string]$OutputPath,

    [switch]$IncludeDatabaseStats,

    [switch]$IncludeContainerCounters
)

$ErrorActionPreference = 'Stop'
$containers = [ordered]@{}
foreach ($name in $Service) {
    $filters = @('--filter', "label=com.docker.compose.service=$name")
    if ($Project) { $filters += @('--filter', "label=com.docker.compose.project=$Project") }
    $ids = @(docker ps @filters --format '{{.ID}}')
    if ($LASTEXITCODE -ne 0 -or $ids.Count -ne 1) {
        throw "Expected exactly one running Compose container for $name."
    }
    $containers[$name] = $ids[0]
}

if (-not $OutputPath) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $OutputPath = Join-Path (Get-Location).Path "$($Service -join '-')-resources-$stamp.csv"
}
$destination = [IO.Path]::GetFullPath($OutputPath)
if (Test-Path -LiteralPath $destination) { throw "File already exists: $destination" }
$null = New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force

# DB의 누적 카운터와 서버 시각을 함께 읽어 k6 구간과 맞춥니다.
$dbQuery = @"
SELECT json_build_object(
    'sampled_at_ms', (extract(epoch FROM clock_timestamp()) * 1000)::bigint,
    'blks_hit', blks_hit,
    'blks_read', blks_read,
    'xact_commit', xact_commit
)
FROM pg_stat_database
WHERE datname = current_database();
"@

$cgroupFiles = @('cpu.stat', 'memory.current', 'memory.stat', 'io.stat') |
    ForEach-Object { "/sys/fs/cgroup/$_" }
$hostMemoryTotal = [long](Get-CimInstance -ClassName Win32_OperatingSystem).TotalVisibleMemorySize * 1024
if ($hostMemoryTotal -le 0) { throw 'Installed Windows memory is unavailable.' }

Write-Output "Collecting $($Service -join ', ') on $env:COMPUTERNAME. Output: $destination"
$culture = [Globalization.CultureInfo]::InvariantCulture
$timer = [Diagnostics.Stopwatch]::StartNew()
while ($timer.Elapsed.TotalSeconds -lt $DurationSeconds) {
    $started = $timer.Elapsed.TotalMilliseconds
    $ids = @($containers.Values)
    $rawStats = @(docker stats --no-stream --format '{{json .}}' @ids)
    if ($LASTEXITCODE -ne 0 -or $rawStats.Count -ne $ids.Count) { throw 'Docker statistics are unavailable.' }
    $statsAt = [DateTime]::UtcNow.ToString('o', $culture)
    $statsById = @{}
    foreach ($line in $rawStats) {
        $stats = $line | ConvertFrom-Json
        $statsById[$stats.ID] = $stats
    }
    $cpu = Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter "Name='_Total'"
    $disk = Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk -Filter "Name='_Total'"
    $memory = Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory
    $hostAt = [DateTime]::UtcNow.ToString('o', $culture)
    if (-not $cpu -or -not $disk -or -not $memory) { throw 'Windows resource counters are unavailable.' }

    $rows = foreach ($name in $containers.Keys) {
        $id = $containers[$name]
        $stats = $statsById[$id]
        if (-not $stats) { throw "Docker statistics are missing for $name." }

        # BlockIO는 Docker가 출력한 누적 읽기와 쓰기 바이트입니다.
        $row = [ordered]@{
            sampled_at_utc = $statsAt
            service = $name
            container_id = $id
            container_cpu_percent = [double]::Parse($stats.CPUPerc.TrimEnd('%'), $culture)
            container_block_io = $stats.BlockIO
            host_cpu_percent = $cpu.PercentProcessorTime
            host_disk_busy_percent = [math]::Max(0, [math]::Min(100, 100 - [int]$disk.PercentIdleTime))
            host_disk_read_bytes_per_second = $disk.DiskReadBytesPersec
            host_disk_write_bytes_per_second = $disk.DiskWriteBytesPersec
            host_sampled_at_utc = $hostAt
            container_memory_usage = $stats.MemUsage
            host_memory_used_bytes = $hostMemoryTotal - [long]$memory.AvailableBytes
            host_memory_total_bytes = $hostMemoryTotal
        }
        if ($IncludeContainerCounters) {
            # Linux cgroup v2 counters retain their original precision for before/after comparisons.
            $counterLines = @(docker exec $id cat @cgroupFiles)
            $counterAt = [DateTime]::UtcNow.ToString('o', $culture)
            if ($LASTEXITCODE -ne 0) { throw "Linux cgroup v2 counters are unavailable for $name." }
            $counterText = $counterLines -join "`n"
            $cpuCounter = [regex]::Match($counterText, '(?m)^usage_usec\s+([0-9]+)$')
            $memoryCounter = [regex]::Match($counterText, '(?m)^([0-9]+)$')
            $inactiveFile = [regex]::Match($counterText, '(?m)^inactive_file\s+([0-9]+)$')
            if (-not ($cpuCounter.Success -and $memoryCounter.Success -and $inactiveFile.Success)) {
                throw "CPU or memory counters are missing for $name."
            }
            $readBytes = 0L
            $writeBytes = 0L
            $reads = [regex]::Matches($counterText, '\brbytes=([0-9]+)')
            foreach ($value in $reads) { $readBytes += [long]$value.Groups[1].Value }
            foreach ($value in [regex]::Matches($counterText, '\bwbytes=([0-9]+)')) {
                $writeBytes += [long]$value.Groups[1].Value
            }
            $row.container_counter_sampled_at_utc = $counterAt
            $row.container_cpu_total_microseconds = [long]$cpuCounter.Groups[1].Value
            $row.container_memory_working_set_bytes = [math]::Max(0L, [long]$memoryCounter.Groups[1].Value - [long]$inactiveFile.Groups[1].Value)
            $row.container_disk_read_total_bytes = $readBytes
            $row.container_disk_write_total_bytes = $writeBytes
            $row.container_disk_device_count = $reads.Count
        }
        if ($IncludeDatabaseStats) {
            $dbJson = $dbQuery | docker exec -i $id sh -c 'exec psql -XAt -v ON_ERROR_STOP=1 -U $POSTGRES_USER -d $POSTGRES_DB'
            if ($LASTEXITCODE -ne 0 -or -not $dbJson) { throw "PostgreSQL statistics are unavailable for $name." }
            $db = $dbJson | ConvertFrom-Json
            $dbTime = [DateTimeOffset]::FromUnixTimeMilliseconds([long]$db.sampled_at_ms)
            $row.database_sampled_at_utc = $dbTime.UtcDateTime.ToString('o', $culture)
            $row.database_blocks_hit = $db.blks_hit
            $row.database_blocks_read = $db.blks_read
            $row.database_commits = $db.xact_commit
        }
        [pscustomobject]$row
    }
    $rows | Export-Csv -LiteralPath $destination -NoTypeInformation -Encoding UTF8 -Append

    $remaining = $IntervalSeconds * 1000 - ($timer.Elapsed.TotalMilliseconds - $started)
    if ($remaining -gt 0) { Start-Sleep -Milliseconds ([int]$remaining) }
}

Write-Output "Resource recording complete: $destination"
