#requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Before,
    [Parameter(Mandatory)][string]$After,
    [string]$CsvPath
)

$ErrorActionPreference = 'Stop'
$beforeRun = Get-Content -LiteralPath $Before -Raw | ConvertFrom-Json
$afterRun = Get-Content -LiteralPath $After -Raw | ConvertFrom-Json

if ($beforeRun.phase -ne 'before' -or $afterRun.phase -ne 'after') {
    throw 'Use the before report for -Before and the after report for -After.'
}
if ($beforeRun.schemaVersion -ne 1 -or $afterRun.schemaVersion -ne 1 -or
    -not $beforeRun.complete -or -not $afterRun.complete) {
    throw 'Both reports must be complete k6 capacity measurements.'
}
if ((ConvertTo-Json -InputObject $beforeRun.config -Depth 8 -Compress) -cne
    (ConvertTo-Json -InputObject $afterRun.config -Depth 8 -Compress)) {
    throw 'Run both phases with the same k6 workload settings.'
}
if (Compare-Object -ReferenceObject @($beforeRun.snapshot.orders) -DifferenceObject @($afterRun.snapshot.orders) `
    -Property userId, count, sha256) {
    throw 'The order data differs between phases.'
}
if (($null -eq $beforeRun.snapshot.buckets) -ne ($null -eq $afterRun.snapshot.buckets)) {
    throw 'Use the same topology verification method in both phases.'
}
if ($null -eq $beforeRun.snapshot.buckets) {
    Write-Warning 'Bucket ownership was checked manually. Confirm 03 stayed on A and 05 moved from A to C.'
}

function Get-RateResults($run) {
    foreach ($rate in $run.config.rates) {
        $trials = @($run.rounds | Where-Object rate -EQ $rate)
        if ($trials.Count -ne $run.config.repetitions) { throw "Missing rounds at $rate requests/sec." }

        # 기준은 모든 반복 회차에 적용하고, 처리량은 회차별 성공 RPS의 중앙값을 사용합니다.
        $successRates = @($trials.successfulRps | Sort-Object)
        $middle = [math]::Floor($successRates.Count / 2)
        $median = $successRates[$middle]
        if ($successRates.Count % 2 -eq 0) {
            $median = ($median + $successRates[$middle - 1]) / 2
        }

        $user1 = @($trials.users | Where-Object userId -EQ 1)
        $user3 = @($trials.users | Where-Object userId -EQ 3)
        [pscustomobject]@{
            Phase = $run.phase
            TargetRps = $rate
            P95User1WorstMs = ($user1.p95Ms | Measure-Object -Maximum).Maximum
            P95User3WorstMs = ($user3.p95Ms | Measure-Object -Maximum).Maximum
            SuccessUser1MinPct = [math]::Round(($user1.successPercent | Measure-Object -Minimum).Minimum, 2)
            SuccessUser3MinPct = [math]::Round(($user3.successPercent | Measure-Object -Minimum).Minimum, 2)
            Dropped = ($trials.users | Measure-Object -Property dropped -Sum).Sum
            MedianSuccessRps = [math]::Round($median, 2)
            Passed = @($trials | Where-Object passed).Count -eq $trials.Count
        }
    }
}

$results = @(Get-RateResults $beforeRun; Get-RateResults $afterRun)
if ($CsvPath) {
    $results | Export-Csv -LiteralPath $CsvPath -Encoding UTF8 -NoTypeInformation -NoClobber
}
$results | Format-Table -AutoSize

$bestByPhase = @{}
foreach ($phase in 'before', 'after') {
    $phaseResults = @($results | Where-Object Phase -EQ $phase)
    $best = $phaseResults | Where-Object Passed |
        Sort-Object -Property MedianSuccessRps, TargetRps -Descending | Select-Object -First 1
    if (-not $best) {
        Write-Host "$phase has no passing rate. Try lower rates in both phases."
        continue
    }

    $bestByPhase[$phase] = $best.MedianSuccessRps
    Write-Host "$phase best tested result: $($best.MedianSuccessRps) successful requests/sec at $($best.TargetRps) scheduled requests/sec."
    if ($phaseResults[-1].Passed) {
        Write-Host "$phase passed at the highest tested rate. The upper limit has not been reached."
    }
    if ($phaseResults | Where-Object { $_.TargetRps -lt $best.TargetRps -and -not $_.Passed }) {
        Write-Warning "$phase failed at a lower rate and passed at a higher rate. Repeat the boundary rates."
    }
}

if ($bestByPhase.Count -eq 2) {
    $gain = [math]::Round($bestByPhase.after - $bestByPhase.before, 2)
    Write-Host "After minus before: $gain successful requests/sec across the tested rates."
}
