# 安装脉客助手（契约第 24.4 节）。
#
# 双击「安装.cmd」时不带参数运行：弹窗口填配对码，最后用一个提示框说结果。
# 自动化用：install.ps1 -Quiet -Code <配对码> -Server <地址>，不弹任何窗口，结果写到标准输出。
#
# 退出码：0 装好并且连上了；1 安装没成功；2 配对没成功；3 电脑上没有 Chrome 也没有 Edge；
#         4 装好了但还没连上服务器；5 装好了，人把配对窗口关掉了。
#
# 安装过程不从网上下载任何东西：要用的文件都在解压出来的这个文件夹里。唯一的联网动作是用配对码连接脉客星球。

param(
    [switch]$Quiet,
    [string]$Code = '',
    [string]$Server = ''
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
$script:MkQuiet = [bool]$Quiet


function Complete-MkInstall {
    param($Ctx, [int]$ExitCode, [string]$Text)
    Close-MkProgress
    $script:MkExit = $ExitCode
    Write-MkLog $Ctx ('结束，退出码 {0}：{1}' -f $ExitCode, ($Text -replace "`r?`n", ' '))
    $kind = 'info'
    if ($ExitCode -eq 1 -or $ExitCode -eq 3) {
        $kind = 'error'
    } elseif ($ExitCode -ne 0) {
        $kind = 'warn'
    }
    [void](Show-MkMessage $Text $kind)
}


function Test-MkPackage {
    # 解压出来的东西齐不齐。返回缺的那一样，不缺返回空串。
    param($Ctx)
    $needed = @('app\mkrunner\__main__.py', 'scripts\status.ps1', 'scripts\uninstall.ps1', 'VERSION')
    if (-not $env:MK_PYTHON) {
        $needed += @('runtime\python.exe', 'runtime\pythonw.exe', 'site-packages')
    }
    foreach ($name in $needed) {
        if (-not (Test-Path -LiteralPath (Join-Path $Ctx.Root $name))) {
            return $name
        }
    }
    return ''
}


function Copy-MkPackage {
    # 把解压出来的整包复制到程序目录，旧版本的同名目录先整个删掉，不留下已经不用的文件。数据目录不动。
    param($Ctx)
    [void][System.IO.Directory]::CreateDirectory($Ctx.Install)
    $folders = @('runtime', 'site-packages', 'app', 'scripts', 'LICENSES')
    foreach ($name in $folders) {
        $target = Join-Path $Ctx.Install $name
        if (-not (Remove-MkTree $target)) {
            throw ('旧版本的文件删不掉（{0}）。可能有文件正被占用：关掉脉客助手的窗口，再双击一次「安装」。' -f $target)
        }
    }
    $step = 0
    foreach ($name in $folders) {
        $step += 1
        $source = Join-Path $Ctx.Root $name
        if (Test-Path -LiteralPath $source) {
            Set-MkProgress ('正在安装脉客助手，请稍等……（{0}/{1}）' -f $step, $folders.Count)
            Copy-Item -LiteralPath $source -Destination (Join-Path $Ctx.Install $name) -Recurse -Force
        }
    }
    foreach ($name in @('VERSION', '安装.cmd')) {
        $source = Join-Path $Ctx.Root $name
        if (Test-Path -LiteralPath $source) {
            Copy-Item -LiteralPath $source -Destination (Join-Path $Ctx.Install $name) -Force
        }
    }
}


function Connect-MkFirstTime {
    # 还没配对过：静默模式用参数里的配对码，否则弹窗口。连上返回 $true；没连上时已经说过原因并定好退出码。
    param($Ctx)
    $address = $Server.Trim()
    if (-not $address) {
        $address = Get-MkServerFile $Ctx
    }
    if (-not $script:MkQuiet) {
        Close-MkProgress
        if (Show-MkPairDialog $Ctx $address) {
            return $true
        }
        Complete-MkInstall $Ctx 5 '脉客助手已经装好，但还没有连接脉客星球。想连接的时候，再双击一次「安装」。'
        return $false
    }
    if (-not $Code.Trim()) {
        Complete-MkInstall $Ctx 2 '还没有连接脉客星球：要用 -Code 给出配对码。'
        return $false
    }
    if (-not $address) {
        Complete-MkInstall $Ctx 2 '不知道该连哪个服务器：包里没有写地址，要用 -Server 给出。'
        return $false
    }
    $pair = Invoke-MkPair $Ctx $Code $address
    if (-not $pair.Ok) {
        Complete-MkInstall $Ctx 2 ('连接没有成功：{0}' -f $pair.Message)
        return $false
    }
    return $true
}


function Start-MkAndWait {
    # 启动脉客助手，等它第一次联系上服务器（最多 20 秒）。
    param($Ctx)
    $now = [datetime]::UtcNow
    $since = $now.AddTicks(-($now.Ticks % 10000000))
    Start-MkRunner $Ctx
    return (Wait-MkOnline $Ctx $since 20)
}


function Invoke-MkInstall {
    $ctx = Get-MkContext (Split-Path -Parent $PSScriptRoot)
    Write-MkLog $ctx ('开始安装，来源 {0}，程序目录 {1}' -f $ctx.Root, $ctx.Install)

    if (-not [Environment]::Is64BitOperatingSystem) {
        Complete-MkInstall $ctx 1 '这台电脑是 32 位的 Windows，装不了脉客助手。需要 64 位的 Windows 10 或更新的系统。'
        return
    }
    $missing = Test-MkPackage $ctx
    if ($missing) {
        $text = '安装包不完整，缺少 {0}。请重新下载，把压缩包整个解压出来之后，再双击里面的「安装」。' -f $missing
        Complete-MkInstall $ctx 1 $text
        return
    }
    if (-not (Find-MkBrowser)) {
        $text = '这台电脑上没有找到 Chrome，也没有找到 Edge。脉客助手要用其中一个浏览器替你打开平台的网页，请先装好 Chrome，再双击一次「安装」。'
        Complete-MkInstall $ctx 3 $text
        return
    }

    Open-MkProgress '正在安装脉客助手，请稍等……'
    # 已经有一个在运行就先请它停下，否则文件换不掉。
    [void](Stop-MkRunner $ctx)
    if (-not (Test-MkSamePath $ctx.Root $ctx.Install)) {
        Copy-MkPackage $ctx
    }
    Set-MkBase $ctx $ctx.Install
    Write-MkLog $ctx '文件已经复制好'

    $status = Get-MkStatus $ctx
    if (-not $status) {
        Complete-MkInstall $ctx 1 '文件复制好了，但脉客助手启动不起来。可能是杀毒软件拦住了，把它放行之后再双击一次「安装」。'
        return
    }
    if (-not $status.paired) {
        if (-not (Connect-MkFirstTime $ctx)) {
            return
        }
        Write-MkLog $ctx '配对成功'
    }

    Install-MkShortcuts $ctx
    # 配对窗口关掉以后还要等几秒到十几秒，这段时间也摆着那个小窗口，免得人以为没反应。
    $waiting = '快好了，正在等脉客助手连上服务器……'
    if ($script:MkProgress) {
        Set-MkProgress $waiting
    } else {
        Open-MkProgress $waiting
    }
    $online = Start-MkAndWait $ctx
    $status = Get-MkStatus $ctx

    # 以前配对过、但网页上已经把这台电脑移除了：凭证失效，脉客助手会自己退出。这时让人用新的配对码重新连一次。
    $revoked = $status -and -not $status.running -and ([string]$status.last_error) -match '重新配对'
    if (-not $online -and $revoked -and -not $script:MkQuiet) {
        Close-MkProgress
        $ask = '这台电脑以前连过脉客星球，但那次连接已经失效了。现在用网页上新的配对码重新连接吗？'
        if (Show-MkMessage $ask -Ask) {
            $address = Get-MkServerFile $ctx
            if (-not $address) {
                $address = [string]$status.server
            }
            if (Show-MkPairDialog $ctx $address) {
                $online = Start-MkAndWait $ctx
                $status = Get-MkStatus $ctx
            }
        }
    }

    if ($online) {
        if ($script:MkQuiet) {
            Write-MkOut ('已安装到 {0}' -f $ctx.Install)
        }
        Complete-MkInstall $ctx 0 '这台电脑已经连上脉客星球，回到网页继续。'
        return
    }
    $reason = ''
    if ($status -and $status.last_error) {
        $reason = (Format-MkWords ([string]$status.last_error)) + '。'
    }
    $text = "已安装，但还没连上服务器。{0}`n`n脉客助手会自己接着试，不用重装。日志在：`n{1}" -f $reason, $ctx.Logs
    Complete-MkInstall $ctx 4 $text
}


# 同一时间只让一个安装在跑：连着双击两次时，第二个直接退出。
$mutex = New-Object System.Threading.Mutex($false, 'Local\MaikeHelperSetup')
$owned = $false
try {
    try {
        $owned = $mutex.WaitOne(0)
    } catch [System.Threading.AbandonedMutexException] {
        $owned = $true
    }
    if (-not $Quiet) {
        Initialize-MkUi
    }
    if (-not $owned) {
        $script:MkExit = 1
        [void](Show-MkMessage '脉客助手正在安装或卸载，等它完成就好，不用再点一次。' 'warn')
    } else {
        Invoke-MkInstall | Out-Null
    }
} catch {
    $script:MkExit = 1
    Close-MkProgress
    try {
        [void](Show-MkMessage ('安装没有成功：{0}' -f $_.Exception.Message) 'error')
    } catch {
        Write-MkOut ('安装没有成功：{0}' -f $_.Exception.Message)
    }
} finally {
    if ($owned) {
        $mutex.ReleaseMutex()
    }
    $mutex.Dispose()
}
exit $script:MkExit
