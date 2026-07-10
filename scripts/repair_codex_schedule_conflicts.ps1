param(
    [string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$CodexRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path,
    [string]$PythonCommand = "python"
)

$ErrorActionPreference = "Stop"

function Register-CodexPythonTask {
    param(
        [string]$TaskName,
        [string]$StartTime,
        [string]$WorkingDirectory,
        [string]$Command
    )

    $taskCommand = "cd /d `"$WorkingDirectory`" && $PythonCommand $Command"
    schtasks /Create /TN $TaskName /TR "cmd /c $taskCommand" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST $StartTime /F | Out-Host
}

function Register-CodexPowerShellTask {
    param(
        [string]$TaskName,
        [string]$StartTime,
        [string]$ScriptPath,
        [string]$Schedule = "WEEKLY"
    )

    $taskCommand = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`""
    if ($Schedule -eq "MINUTE") {
        schtasks /Create /TN $TaskName /TR $taskCommand /SC MINUTE /MO 5 /ST "00:00" /F | Out-Host
    } else {
        schtasks /Create /TN $TaskName /TR $taskCommand /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST $StartTime /F | Out-Host
    }
}

$FullRefreshScript = Join-Path $CodexRoot "scripts\run_full_local_refresh.ps1"
$IntradayScript = Join-Path $CodexRoot "scripts\run_intraday_monitor.ps1"

Register-CodexPythonTask `
    -TaskName "CodexStockPreTelegram" `
    -StartTime "08:25" `
    -WorkingDirectory $CodexRoot `
    -Command "run_analysis.py pre --telegram"

Register-CodexPythonTask `
    -TaskName "CodexStockThemeAlerts" `
    -StartTime "08:55" `
    -WorkingDirectory $CodexRoot `
    -Command "run_analysis.py alerts --telegram"

Register-CodexPowerShellTask `
    -TaskName "CodexStockFullLocalRefresh1500" `
    -StartTime "14:45" `
    -ScriptPath $FullRefreshScript

Register-CodexPythonTask `
    -TaskName "CodexStockAfterTelegram" `
    -StartTime "15:50" `
    -WorkingDirectory $CodexRoot `
    -Command "run_analysis.py after --telegram"

Register-CodexPythonTask `
    -TaskName "CodexDashboardAfterSync" `
    -StartTime "16:20" `
    -WorkingDirectory $ProjectRoot `
    -Command "scripts\auto_refresh_pipeline.py --target local"

Register-CodexPythonTask `
    -TaskName "CodexMajorHolderFullBackfill" `
    -StartTime "18:10" `
    -WorkingDirectory $ProjectRoot `
    -Command "scripts\backfill_major_holders.py --scheduled-batch --batch-size 60 --sleep-seconds 1.5 --resume"

Register-CodexPythonTask `
    -TaskName "CodexPickerPublicDeploy" `
    -StartTime "20:30" `
    -WorkingDirectory $ProjectRoot `
    -Command "scripts\auto_refresh_pipeline.py --target picker --deploy"

Register-CodexPowerShellTask `
    -TaskName "CodexStockIntradayMonitor" `
    -StartTime "00:00" `
    -ScriptPath $IntradayScript `
    -Schedule "MINUTE"

Write-Host "已套用 Codex 排程衝突修復方案："
Write-Host "- CodexStockPreTelegram：08:25"
Write-Host "- CodexStockThemeAlerts：08:55"
Write-Host "- CodexStockFullLocalRefresh1500：14:45"
Write-Host "- CodexStockAfterTelegram：15:50"
Write-Host "- CodexDashboardAfterSync：16:20"
Write-Host "- CodexMajorHolderFullBackfill：18:10"
Write-Host "- CodexPickerPublicDeploy：20:30"
Write-Host "- CodexStockIntradayMonitor：每 5 分鐘，腳本內限制盤中時段"
