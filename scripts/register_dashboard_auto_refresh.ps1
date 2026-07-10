param(
    [string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$PythonCommand = "python"
)

$ErrorActionPreference = "Stop"

function Register-CodexTask {
    param(
        [string]$TaskName,
        [string]$StartTime,
        [string]$PipelineArgs
    )

    $command = "cd /d `"$ProjectRoot`" && $PythonCommand scripts\auto_refresh_pipeline.py $PipelineArgs"
    schtasks /Create /TN $TaskName /TR "cmd /c $command" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST $StartTime /F | Out-Host
}

function Register-CodexRawTask {
    param(
        [string]$TaskName,
        [string]$StartTime,
        [string]$Command
    )

    $taskCommand = "cd /d `"$ProjectRoot`" && $Command"
    schtasks /Create /TN $TaskName /TR "cmd /c $taskCommand" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST $StartTime /F | Out-Host
}

Register-CodexTask `
    -TaskName "CodexDashboardAfterSync" `
    -StartTime "15:45" `
    -PipelineArgs "--target local"

Register-CodexRawTask `
    -TaskName "CodexMajorHolderFullBackfill" `
    -StartTime "18:10" `
    -Command "$PythonCommand scripts\backfill_major_holders.py --scheduled-batch --batch-size 60 --sleep-seconds 1.5 --resume"

Register-CodexTask `
    -TaskName "CodexPickerPublicDeploy" `
    -StartTime "20:30" `
    -PipelineArgs "--target picker --deploy"

Write-Host "已註冊本機自動更新排程："
Write-Host "- CodexDashboardAfterSync：週一到週五 15:45，執行 --target local"
Write-Host "- CodexMajorHolderFullBackfill：週一到週五 18:10，固定批次補齊 400 張大戶資料，失敗優先重跑"
Write-Host "- CodexPickerPublicDeploy：週一到週五 20:30，執行 --target picker --deploy"
