# 卸载脉客助手：停掉它 → 删快捷方式 → 删程序目录 → 问一句要不要连登录信息和日志一起删（默认不删）。
#
# 开始菜单里的「卸载脉客助手」打开的就是它。
# 自动化用：uninstall.ps1 -Quiet [-RemoveData]，不弹窗口，结果写到标准输出；不带 -RemoveData 时数据目录留着。
#
# 这个脚本自己就在要删的程序目录里，所以先把自己复制到临时目录，从那里再运行一次（-Relocated 是给那一次用的）。

param(
    [switch]$Quiet,
    [switch]$RemoveData,
    [switch]$Relocated
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
$script:MkQuiet = [bool]$Quiet


function Start-MkRelocated {
    # 把卸载要用的两个脚本复制到临时目录，从那里重新运行。静默模式等它跑完，把它说的话和退出码原样带回来。
    param($Ctx)
    $folder = Join-Path ([System.IO.Path]::GetTempPath()) ('maike-uninstall-' + [guid]::NewGuid().ToString('N'))
    $scripts = Join-Path $folder 'scripts'
    [void][System.IO.Directory]::CreateDirectory($scripts)
    foreach ($name in @('common.ps1', 'uninstall.ps1')) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $scripts $name) -Force
    }
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass')
    if (-not $Quiet) {
        $arguments += @('-WindowStyle', 'Hidden')
    }
    $arguments += @('-File', (Join-Path $scripts 'uninstall.ps1'), '-Relocated')
    if ($Quiet) {
        $arguments += '-Quiet'
    }
    if ($RemoveData) {
        $arguments += '-RemoveData'
    }
    $line = ($arguments | ForEach-Object { ConvertTo-MkArgument $_ }) -join ' '
    # 那一份不能把自己的目录当工作目录，否则它跑完删不掉自己。
    $workdir = [System.IO.Path]::GetTempPath()
    if (-not $Quiet) {
        Start-Process -FilePath $Ctx.PowerShell -ArgumentList $line -WorkingDirectory $workdir -WindowStyle Hidden
        return
    }
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $Ctx.PowerShell
    $info.Arguments = $line
    $info.WorkingDirectory = $workdir
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $info
    [void]$process.Start()
    $said = $process.StandardOutput.ReadToEnd()
    $process.WaitForExit()
    foreach ($text in ($said -split "`r?`n")) {
        if ($text.Trim()) {
            Write-MkOut $text
        }
    }
    $script:MkExit = $process.ExitCode
}


function Complete-MkUninstall {
    param([int]$ExitCode, [string]$Text)
    $script:MkExit = $ExitCode
    $kind = 'info'
    if ($ExitCode -ne 0) {
        $kind = 'error'
    }
    [void](Show-MkMessage $Text $kind)
}


function Invoke-MkUninstall {
    param($Ctx)
    Set-MkBase $Ctx $Ctx.Install
    $exists = Test-Path -LiteralPath $Ctx.Install
    $installed = Test-MkProgramDir $Ctx.Install
    $links = @($Ctx.StartupLink, $Ctx.StatusLink, $Ctx.UninstallLink) | Where-Object { Test-Path -LiteralPath $_ }
    if (-not $exists -and -not $links) {
        Complete-MkUninstall 0 '这台电脑上没有装脉客助手。'
        return
    }
    if ($exists -and -not $installed) {
        $text = '{0} 里的文件不完整，认不出是不是脉客助手，所以没有删。重新安装一次，再来卸载。' -f $Ctx.Install
        Complete-MkUninstall 1 $text
        return
    }
    if (-not $Quiet) {
        $ask = '确定要卸载脉客助手吗？卸载以后，这台电脑不会再替你发内容、回评论，网页上它会显示成离线。'
        if (-not (Show-MkMessage $ask -Ask -DefaultNo)) {
            return
        }
    }
    if (Test-Path -LiteralPath $Ctx.Data) {
        Write-MkLog $Ctx ('开始卸载，程序目录 {0}' -f $Ctx.Install)
    }

    if ($installed) {
        [void](Stop-MkRunner $Ctx)
    }
    Remove-MkShortcuts $Ctx
    if ($exists -and -not (Remove-MkTree $Ctx.Install)) {
        $text = '有文件删不掉，可能还有脉客助手的窗口开着。把它们关掉，再卸载一次。没删掉的文件在：{0}' -f $Ctx.Install
        Complete-MkUninstall 1 $text
        return
    }
    if (-not $Ctx.TestInstall) {
        # 程序目录的上一级（Maike）空了就一起删掉，不留空文件夹。
        $parent = Split-Path -Parent $Ctx.Install
        if ((Test-Path -LiteralPath $parent) -and @(Get-ChildItem -LiteralPath $parent -Force).Count -eq 0) {
            Remove-Item -LiteralPath $parent -Force -ErrorAction SilentlyContinue
        }
    }

    $wipe = [bool]$RemoveData
    $hasData = (Test-Path -LiteralPath $Ctx.Data) -and @(Get-ChildItem -LiteralPath $Ctx.Data -Force).Count -gt 0
    if (-not $Quiet -and $hasData) {
        $ask = "要同时删掉这台电脑上保存的平台登录信息和日志吗？`n`n选「否」会留着，以后重新安装不用再扫码登录各个平台账号。"
        $wipe = Show-MkMessage $ask -Ask -DefaultNo
    }
    if (($wipe -or -not $hasData) -and (Test-MkDataDir $Ctx.Data)) {
        if (-not (Remove-MkTree $Ctx.Data)) {
            Complete-MkUninstall 1 ('脉客助手已经卸载，但登录信息和日志没有删干净，还在：{0}' -f $Ctx.Data)
            return
        }
    }
    if (Test-Path -LiteralPath $Ctx.Data) {
        Write-MkLog $Ctx '卸载完成，数据目录保留'
        Complete-MkUninstall 0 ("脉客助手已经卸载。平台登录信息和日志还留在这台电脑上，以后重新安装不用再登录：`n{0}" -f $Ctx.Data)
    } else {
        Complete-MkUninstall 0 '脉客助手已经卸载，这台电脑上保存的登录信息和日志也删掉了。'
    }
}


$mutex = $null
$owned = $false
try {
    # 不停在程序目录里，这个目录才删得掉。PowerShell 自己的当前位置和进程的工作目录是两回事，都要挪开。
    Set-Location -LiteralPath ([System.IO.Path]::GetTempPath())
    [Environment]::CurrentDirectory = [System.IO.Path]::GetTempPath()
    if (-not $Quiet) {
        Initialize-MkUi
    }
    $ctx = Get-MkContext (Split-Path -Parent $PSScriptRoot)
    if (-not $Relocated -and (Test-MkSamePath $ctx.Root $ctx.Install)) {
        Start-MkRelocated $ctx
    } else {
        $mutex = New-Object System.Threading.Mutex($false, 'Local\MaikeHelperSetup')
        try {
            $owned = $mutex.WaitOne(0)
        } catch [System.Threading.AbandonedMutexException] {
            $owned = $true
        }
        if (-not $owned) {
            Complete-MkUninstall 1 '脉客助手正在安装或卸载，等它完成就好，不用再点一次。'
        } else {
            Invoke-MkUninstall $ctx | Out-Null
        }
    }
} catch {
    $script:MkExit = 1
    try {
        [void](Show-MkMessage ('卸载没有成功：{0}' -f $_.Exception.Message) 'error')
    } catch {
        Write-MkOut ('卸载没有成功：{0}' -f $_.Exception.Message)
    }
} finally {
    if ($mutex) {
        if ($owned) {
            $mutex.ReleaseMutex()
        }
        $mutex.Dispose()
    }
    if ($Relocated) {
        # 临时目录里的这一份用完就删。只删自己建的那个目录。
        $own = Split-Path -Parent $PSScriptRoot
        $inTemp = (Get-MkFullPath $own).StartsWith((Get-MkFullPath ([System.IO.Path]::GetTempPath())), [System.StringComparison]::OrdinalIgnoreCase)
        if ($inTemp -and (Split-Path -Leaf $own) -like 'maike-uninstall-*') {
            Remove-Item -LiteralPath $own -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
exit $script:MkExit
