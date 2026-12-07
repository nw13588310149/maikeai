# 脉客助手的安装、状态、卸载三个脚本共用的函数（契约第 24 节）。
#
# 在 Windows 自带的 PowerShell 5.1 上运行，不用任何额外的库。文件是 UTF-8 带 BOM（打包工具会整理）。
# 写给商家看的字统一叫「脉客助手」。字符串里不要用弯引号，PowerShell 会把它当成引号。
#
# 环境变量（测试和调试用）：
#   MK_INSTALL_DIR    程序目录。设置了就是测试安装，这时必须同时设置下面两个，不会碰真实的目录
#   MK_RUNNER_HOME    数据目录
#   MK_SHORTCUT_DIR   开机启动和开始菜单的快捷方式都放到这里
#   MK_PYTHON         用这个 Python 代替包里的（只给自动化测试用）
#   MK_BROWSER_PATHS  用这几个路径代替默认的浏览器位置，分号隔开（只给自动化测试用）
#   MK_UI_SNAPSHOT    不显示窗口，把窗口画成图片存到这个目录，提示文字记到 messages.txt（只给自动化测试用）。
#                     这时 MK_UI_CODE、MK_UI_SERVER 是替人填的配对码和地址，MK_UI_ANSWER=yes 是对提问答「是」，
#                     MK_UI_CLICK 是状态窗口里替人点的那个按钮上的字

$script:MkTitle = '脉客助手'
$script:MkQuiet = $false
$script:MkExit = 0
$script:MkProgress = $null
$script:MkRunArgs = '-X utf8 -m mkrunner run'


function Get-MkFullPath {
    param([string]$Path)
    return [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
}


function Test-MkSamePath {
    param([string]$Left, [string]$Right)
    return [string]::Equals((Get-MkFullPath $Left), (Get-MkFullPath $Right), [System.StringComparison]::OrdinalIgnoreCase)
}


function Set-MkBase {
    # Base 是当前用来运行脉客助手的那一份文件：安装前是解压出来的包，复制完以后是程序目录。
    param($Ctx, [string]$Base)
    $Ctx.Base = Get-MkFullPath $Base
    if ($env:MK_PYTHON) {
        $env:PYTHONPATH = Join-Path $Ctx.Base 'app'
    }
}


function Get-MkContext {
    param([string]$Root)
    $testInstall = [bool]$env:MK_INSTALL_DIR
    if ($testInstall) {
        if (-not $env:MK_RUNNER_HOME -or -not $env:MK_SHORTCUT_DIR) {
            throw '设置了 MK_INSTALL_DIR 就是测试安装，必须同时设置 MK_RUNNER_HOME 和 MK_SHORTCUT_DIR，免得动到真实的数据目录和开始菜单。'
        }
        $install = $env:MK_INSTALL_DIR
    } else {
        $install = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Maike\runner'
    }
    if ($env:MK_RUNNER_HOME) {
        $data = $env:MK_RUNNER_HOME
    } elseif ($env:APPDATA) {
        $data = Join-Path $env:APPDATA 'Maike'
    } else {
        $data = Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'Maike'
    }
    if ($env:MK_SHORTCUT_DIR) {
        $startup = Join-Path $env:MK_SHORTCUT_DIR 'Startup'
        $menu = Join-Path $env:MK_SHORTCUT_DIR 'Programs\脉客助手'
    } else {
        $startup = [Environment]::GetFolderPath('Startup')
        $menu = Join-Path ([Environment]::GetFolderPath('Programs')) '脉客助手'
    }
    $data = Get-MkFullPath $data
    $ctx = @{
        Root          = Get-MkFullPath $Root
        Base          = ''
        Install       = Get-MkFullPath $install
        Data          = $data
        Logs          = Join-Path $data 'logs'
        StartupLink   = Join-Path $startup '脉客助手.lnk'
        MenuDir       = $menu
        StatusLink    = Join-Path $menu '脉客助手.lnk'
        UninstallLink = Join-Path $menu '卸载脉客助手.lnk'
        TestInstall   = $testInstall
        PowerShell    = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    }
    Set-MkBase $ctx $ctx.Root
    return $ctx
}


function Write-MkOut {
    # 静默模式的结果写到标准输出。被别的程序接走时按 UTF-8 写，不受控制台代码页影响。
    param([string]$Text)
    if ([Console]::IsOutputRedirected) {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Text + "`n")
        $stream = [Console]::OpenStandardOutput()
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush()
    } else {
        [Console]::WriteLine($Text)
    }
}


function Write-MkLog {
    # 安装和卸载的经过记在数据目录的 logs\install.log 里。不记配对码，也不记凭证。
    param($Ctx, [string]$Text)
    try {
        [void][System.IO.Directory]::CreateDirectory($Ctx.Logs)
        $line = '{0} {1}' -f (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'), $Text
        $encoding = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::AppendAllText((Join-Path $Ctx.Logs 'install.log'), $line + "`r`n", $encoding)
    } catch {
    }
}


function ConvertTo-MkArgument {
    # 按 Windows 命令行的规矩给一个参数加引号。
    param([string]$Value)
    if ($Value -ne '' -and $Value -notmatch '[\s"]') {
        return $Value
    }
    $escaped = $Value -replace '(\\*)"', '$1$1\"'
    $escaped = $escaped -replace '(\\+)$', '$1$1'
    return '"' + $escaped + '"'
}


function Get-MkPython {
    param($Ctx, [switch]$Windowless)
    if ($env:MK_PYTHON) {
        if ($Windowless) {
            $sibling = Join-Path (Split-Path -Parent $env:MK_PYTHON) 'pythonw.exe'
            if (Test-Path -LiteralPath $sibling) {
                return $sibling
            }
        }
        return $env:MK_PYTHON
    }
    if ($Windowless) {
        return Join-Path $Ctx.Base 'runtime\pythonw.exe'
    }
    return Join-Path $Ctx.Base 'runtime\python.exe'
}


function Invoke-MkRunner {
    # 运行一条脉客助手的命令并取回它说的话。返回 @{ ExitCode; Output; Error }。
    param($Ctx, [string[]]$Arguments, [int]$TimeoutSeconds = 60)
    $python = Get-MkPython $Ctx
    if (-not (Test-Path -LiteralPath $python)) {
        return @{ ExitCode = -2; Output = ''; Error = ('找不到 {0}' -f $python) }
    }
    [void][System.IO.Directory]::CreateDirectory($Ctx.Data)
    $all = @('-X', 'utf8', '-m', 'mkrunner') + $Arguments
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $python
    $info.Arguments = (($all | ForEach-Object { ConvertTo-MkArgument $_ }) -join ' ')
    $info.WorkingDirectory = $Ctx.Data
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $info.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $info
    try {
        [void]$process.Start()
    } catch {
        return @{ ExitCode = -2; Output = ''; Error = $_.Exception.Message }
    }
    $stdout = $process.StandardOutput.ReadToEndAsync()
    $stderr = $process.StandardError.ReadToEndAsync()
    if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
        try {
            $process.Kill()
        } catch {
        }
        return @{ ExitCode = -1; Output = ''; Error = '等了太久没有结果' }
    }
    $process.WaitForExit()
    return @{ ExitCode = $process.ExitCode; Output = $stdout.Result.Trim(); Error = $stderr.Result.Trim() }
}


function Get-MkLastLine {
    param([string]$Text)
    $lines = @($Text -split "`r?`n" | Where-Object { $_.Trim() })
    if ($lines.Count -eq 0) {
        return ''
    }
    return $lines[$lines.Count - 1].Trim()
}


function Get-MkStatus {
    # 脉客助手自己报的状态（status --json）。问不到返回 $null。
    param($Ctx)
    $result = Invoke-MkRunner $Ctx @('status', '--json') 30
    if ($result.ExitCode -ne 0) {
        return $null
    }
    try {
        return (Get-MkLastLine $result.Output | ConvertFrom-Json)
    } catch {
        return $null
    }
}


function ConvertTo-MkTime {
    # 把状态里的时间（世界时，形如 2026-12-04T02:20:31Z）变成 DateTime（世界时）。看不懂返回 $null。
    param($Value)
    if ($null -eq $Value -or $Value -eq '') {
        return $null
    }
    if ($Value -is [datetime]) {
        return $Value.ToUniversalTime()
    }
    $styles = [System.Globalization.DateTimeStyles]::AssumeUniversal -bor [System.Globalization.DateTimeStyles]::AdjustToUniversal
    $parsed = [datetime]::MinValue
    $culture = [System.Globalization.CultureInfo]::InvariantCulture
    if ([datetime]::TryParse([string]$Value, $culture, $styles, [ref]$parsed)) {
        return $parsed
    }
    return $null
}


function Format-MkWords {
    # 脉客助手报错时用的是开发说法，给商家看之前换成他们见过的词。
    param([string]$Text)
    $clean = $Text -replace '控制面', '脉客星球的服务器'
    $clean = $clean -replace '执行端', '脉客助手'
    return $clean
}


function Invoke-MkPair {
    # 用配对码连接脉客星球。返回 @{ Ok; Message }，Message 是失败原因。
    param($Ctx, [string]$Code, [string]$Server)
    $result = Invoke-MkRunner $Ctx @('pair', '--server', $Server.Trim(), '--code', $Code.Trim()) 90
    if ($result.ExitCode -eq 0) {
        return @{ Ok = $true; Message = '' }
    }
    $reason = Get-MkLastLine $result.Output
    if (-not $reason) {
        $reason = Get-MkLastLine $result.Error
    }
    if (-not $reason) {
        $reason = '没有连上，原因不明。'
    }
    return @{ Ok = $false; Message = (Format-MkWords $reason) }
}


function Get-MkServerFile {
    # 打包时写进包里的服务器地址（scripts\server.txt）。没有就是空串。
    param($Ctx)
    foreach ($folder in @($Ctx.Base, $Ctx.Root, $Ctx.Install)) {
        $path = Join-Path $folder 'scripts\server.txt'
        if (Test-Path -LiteralPath $path) {
            $text = [System.IO.File]::ReadAllText($path, [System.Text.Encoding]::UTF8).Trim()
            if ($text) {
                return $text
            }
        }
    }
    return ''
}


function Start-MkIfPaired {
    # 启动或修复已配对的脉客助手。进程还在但心跳已经过期时，先重启，避免网页显示离线却无法拉起。
    param($Ctx)
    $status = Get-MkStatus $Ctx
    if (-not $status) {
        return '脉客助手的文件可能不完整，重新安装一次试试。'
    }
    if (-not $status.paired) {
        return '还没有连接脉客星球，先点「重新配对」。'
    }
    $healthy = $false
    if ($status.running -and -not $status.last_error) {
        $at = ConvertTo-MkTime $status.last_heartbeat_at
        if ($at -and (([datetime]::UtcNow - $at).TotalSeconds -lt 90)) {
            $healthy = $true
        }
    }
    if ($healthy) {
        return ''
    }
    if ($status.running) {
        [void](Stop-MkRunner $Ctx)
    }
    $since = [datetime]::UtcNow
    Start-MkRunner $Ctx
    if (Wait-MkOnline $Ctx $since 20) {
        return ''
    }
    $after = Get-MkStatus $Ctx
    if ($after -and $after.last_error) {
        return (Format-MkWords ([string]$after.last_error))
    }
    return '启动之后还没有连上服务器，请稍后再试。'
}


function Register-MkProtocol {
    # 注册 maike://start，网页可以唤起同一台电脑上已经安装的脉客助手。
    param($Ctx)
    if ($Ctx.TestInstall) {
        return
    }
    $key = 'HKCU:\Software\Classes\maike'
    $command = Join-Path $key 'shell\open\command'
    [void](New-Item -Path $command -Force)
    Set-Item -Path $key -Value 'URL:脉客助手协议'
    [void](New-ItemProperty -Path $key -Name 'URL Protocol' -Value '' -PropertyType String -Force)
    $script = Join-Path $Ctx.Install 'scripts\protocol.ps1'
    $args = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File {0} "%1"' -f (ConvertTo-MkArgument $script)
    Set-Item -Path $command -Value ((ConvertTo-MkArgument $Ctx.PowerShell) + ' ' + $args)
}


function Unregister-MkProtocol {
    param($Ctx)
    if ($Ctx.TestInstall) {
        return
    }
    $key = 'HKCU:\Software\Classes\maike'
    if (Test-Path -LiteralPath $key) {
        Remove-Item -LiteralPath $key -Recurse -Force -ErrorAction SilentlyContinue
    }
}


function Start-MkRunner {
    # 不带窗口地把脉客助手启动起来，和开机自启用的是同一条命令。
    param($Ctx)
    [void][System.IO.Directory]::CreateDirectory($Ctx.Data)
    $exe = Get-MkPython $Ctx -Windowless
    Start-Process -FilePath $exe -ArgumentList $script:MkRunArgs -WorkingDirectory $Ctx.Data -WindowStyle Hidden
}


function Stop-MkRunner {
    # 请正在运行的那一个脉客助手停下（它按数据目录里的记录找，只动那一个进程）。
    param($Ctx)
    $result = Invoke-MkRunner $Ctx @('stop') 45
    return ($result.ExitCode -eq 0)
}


function Wait-MkOnline {
    # 等脉客助手启动后第一次联系上服务器。Since 是启动前的时间（世界时，整秒）。
    param($Ctx, [datetime]$Since, [int]$Seconds = 20)
    $deadline = (Get-Date).AddSeconds($Seconds)
    $started = Get-Date
    $idle = 0
    while ((Get-Date) -lt $deadline) {
        $status = Get-MkStatus $Ctx
        if ($status) {
            if ($status.running) {
                $idle = 0
                $at = ConvertTo-MkTime $status.last_heartbeat_at
                if ($at -and $at -ge $Since -and -not $status.last_error) {
                    return $true
                }
            } else {
                $idle += 1
                # 启动了几秒还是没在运行，说明它自己退出了（比如连接已经失效），不用等满。
                if ($idle -ge 3 -and ((Get-Date) - $started).TotalSeconds -ge 5) {
                    return $false
                }
            }
        }
        Start-Sleep -Milliseconds 600
    }
    return $false
}


function Find-MkBrowser {
    # 脉客助手用电脑上已有的 Chrome 或 Edge，不自己下载浏览器。返回 Chrome、Edge 或空串。
    if ($env:MK_BROWSER_PATHS) {
        foreach ($path in ($env:MK_BROWSER_PATHS -split ';')) {
            if ($path -and (Test-Path -LiteralPath $path)) {
                return 'Chrome'
            }
        }
        return ''
    }
    $roots = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) | Where-Object { $_ }
    foreach ($root in $roots) {
        if (Test-Path -LiteralPath (Join-Path $root 'Google\Chrome\Application\chrome.exe')) {
            return 'Chrome'
        }
    }
    foreach ($root in $roots) {
        if (Test-Path -LiteralPath (Join-Path $root 'Microsoft\Edge\Application\msedge.exe')) {
            return 'Edge'
        }
    }
    return ''
}


function Remove-MkTree {
    # 删一个目录，删不掉（文件刚被放开、杀毒软件正在扫）就等一下再试。返回是否删干净了。
    param([string]$Path)
    for ($round = 0; $round -lt 6; $round++) {
        if (-not (Test-Path -LiteralPath $Path)) {
            return $true
        }
        try {
            Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction Stop
        } catch {
            Start-Sleep -Milliseconds 800
        }
    }
    return (-not (Test-Path -LiteralPath $Path))
}


function Test-MkProgramDir {
    # 这个目录是不是装好的脉客助手。整个删除之前先认一下，免得删错地方。
    param([string]$Path)
    if (-not $Path -or -not (Test-Path -LiteralPath $Path)) {
        return $false
    }
    $full = Get-MkFullPath $Path
    if (-not [System.IO.Path]::GetDirectoryName($full)) {
        return $false
    }
    $marks = @('scripts\common.ps1', 'app\mkrunner\__main__.py')
    foreach ($mark in $marks) {
        if (-not (Test-Path -LiteralPath (Join-Path $full $mark))) {
            return $false
        }
    }
    return $true
}


function Test-MkDataDir {
    # 这个目录是不是脉客助手的数据目录（或者是空的）。整个删除之前先认一下。
    param([string]$Path)
    if (-not $Path -or -not (Test-Path -LiteralPath $Path)) {
        return $false
    }
    $full = Get-MkFullPath $Path
    if (-not [System.IO.Path]::GetDirectoryName($full)) {
        return $false
    }
    foreach ($mark in @('runner.json', 'runtime.json', 'logs', 'profiles')) {
        if (Test-Path -LiteralPath (Join-Path $full $mark)) {
            return $true
        }
    }
    return (@(Get-ChildItem -LiteralPath $full -Force).Count -eq 0)
}


function New-MkShortcut {
    param(
        [string]$Path,
        [string]$Target,
        [string]$Arguments,
        [string]$WorkingDirectory,
        [string]$Description
    )
    $folder = Split-Path -Parent $Path
    [void][System.IO.Directory]::CreateDirectory($folder)
    # 先用一个英文名存好再改名：系统自带的这个组件保存中文文件名在少数电脑上会出错。
    $temp = Join-Path $folder ('mk-' + [guid]::NewGuid().ToString('N') + '.lnk')
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($temp)
    $link.TargetPath = $Target
    $link.Arguments = $Arguments
    if ($WorkingDirectory) {
        $link.WorkingDirectory = $WorkingDirectory
    }
    $link.Description = $Description
    # 7 是最小化：打开状态窗口时那个一闪而过的黑窗口不会挡在前面。
    $link.WindowStyle = 7
    $link.Save()
    if (Test-Path -LiteralPath $Path) {
        Remove-Item -LiteralPath $Path -Force
    }
    [System.IO.File]::Move($temp, $Path)
}


function Install-MkShortcuts {
    # 开机自启（「启动」文件夹里的快捷方式，不写注册表、不建服务）和开始菜单里的两个入口。
    param($Ctx)
    $template = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"'
    $pythonw = Get-MkPython $Ctx -Windowless
    [void][System.IO.Directory]::CreateDirectory($Ctx.Data)
    New-MkShortcut $Ctx.StartupLink $pythonw $script:MkRunArgs $Ctx.Data '脉客助手'
    $status = $template -f (Join-Path $Ctx.Install 'scripts\status.ps1')
    New-MkShortcut $Ctx.StatusLink $Ctx.PowerShell $status '' '查看脉客助手的状态'
    $uninstall = $template -f (Join-Path $Ctx.Install 'scripts\uninstall.ps1')
    New-MkShortcut $Ctx.UninstallLink $Ctx.PowerShell $uninstall '' '卸载脉客助手'
    Register-MkProtocol $Ctx
}


function Remove-MkShortcuts {
    param($Ctx)
    Unregister-MkProtocol $Ctx
    foreach ($path in @($Ctx.StartupLink, $Ctx.StatusLink, $Ctx.UninstallLink)) {
        if (Test-Path -LiteralPath $path) {
            Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        }
    }
    if ((Test-Path -LiteralPath $Ctx.MenuDir) -and @(Get-ChildItem -LiteralPath $Ctx.MenuDir -Force).Count -eq 0) {
        Remove-Item -LiteralPath $Ctx.MenuDir -Force -ErrorAction SilentlyContinue
    }
}


function Get-MkStatusLines {
    # 把状态换成给人看的几行字。返回一组 @{ Label; Value }。
    param($Status, $Ctx)
    $lines = @()
    if (-not $Status) {
        $lines += @{ Label = '状态'; Value = '查不到，脉客助手的文件可能不完整，重新安装一次试试' }
        return $lines
    }
    if ($Status.running) {
        $lines += @{ Label = '状态'; Value = '正在运行' }
    } else {
        $lines += @{ Label = '状态'; Value = '没有在运行' }
    }
    if ($Status.paired) {
        $where = [string]$Status.workspace_name
        if (-not $where) {
            $where = '脉客星球'
        }
        $lines += @{ Label = '连接'; Value = ('已经连上「{0}」，这台电脑在网页上叫「{1}」' -f $where, $Status.name) }
    } else {
        $lines += @{ Label = '连接'; Value = '还没有连接脉客星球，点「重新配对」填配对码' }
    }
    $at = ConvertTo-MkTime $Status.last_heartbeat_at
    if ($at) {
        $lines += @{ Label = '上次联系服务器'; Value = $at.ToLocalTime().ToString('yyyy-MM-dd HH:mm:ss') }
    } else {
        $lines += @{ Label = '上次联系服务器'; Value = '还没有联系过' }
    }
    if ($Status.last_error) {
        $lines += @{ Label = '最近的问题'; Value = (Format-MkWords ([string]$Status.last_error)) }
    } else {
        $lines += @{ Label = '最近的问题'; Value = '没有' }
    }
    $channel = [string]$Status.browser_channel
    if ($channel -eq 'chrome') {
        $browser = 'Chrome'
    } elseif ($channel -eq 'msedge') {
        $browser = 'Edge'
    } elseif ($channel -eq 'chromium') {
        $browser = 'Chromium'
    } else {
        $browser = '用到的时候先找 Chrome，没有再用 Edge'
    }
    $lines += @{ Label = '浏览器'; Value = $browser }
    $lines += @{ Label = '版本'; Value = [string]$Status.version }
    if ($Status.upgrade) {
        $lines += @{ Label = '更新'; Value = (Format-MkWords ([string]$Status.upgrade)) }
    }
    $lines += @{ Label = '日志'; Value = $Ctx.Logs }
    return $lines
}


# ---------- 窗口 ----------

function Initialize-MkUi {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    [System.Windows.Forms.Application]::EnableVisualStyles()
}


function Add-MkSnapshotText {
    param([string]$Text)
    [void][System.IO.Directory]::CreateDirectory($env:MK_UI_SNAPSHOT)
    $encoding = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::AppendAllText((Join-Path $env:MK_UI_SNAPSHOT 'messages.txt'), $Text + "`n---`n", $encoding)
}


function Save-MkFormImage {
    # 不把窗口显示出来，直接画成一张图（自动化测试用它检查窗口搭得起来、字放得下）。
    param($Form, [string]$Name)
    [void][System.IO.Directory]::CreateDirectory($env:MK_UI_SNAPSHOT)
    $flags = [System.Reflection.BindingFlags]'Instance, NonPublic'
    $create = [System.Windows.Forms.Control].GetMethod('CreateControl', $flags, $null, [Type[]]@([bool]), $null)
    [void]$create.Invoke($Form, @($true))
    $Form.PerformLayout()
    $bitmap = New-Object System.Drawing.Bitmap($Form.Width, $Form.Height)
    $area = New-Object System.Drawing.Rectangle(0, 0, $Form.Width, $Form.Height)
    $Form.DrawToBitmap($bitmap, $area)
    $bitmap.Save((Join-Path $env:MK_UI_SNAPSHOT ($Name + '.png')), [System.Drawing.Imaging.ImageFormat]::Png)
    $bitmap.Dispose()
}


function Invoke-MkClick {
    # 自动化测试用：照窗口系统的方式触发一个按钮的点击事件（窗口没有显示出来时 PerformClick 不起作用）。
    param($Button)
    $flags = [System.Reflection.BindingFlags]'Instance, NonPublic'
    $method = [System.Windows.Forms.Button].GetMethod('OnClick', $flags)
    [void]$method.Invoke($Button, @([System.EventArgs]::Empty))
}


function Show-MkMessage {
    # 说一句话，或者问一个是与否的问题。静默模式写到标准输出，不问问题。
    param([string]$Text, [string]$Kind = 'info', [switch]$Ask, [switch]$DefaultNo)
    if ($script:MkQuiet) {
        Write-MkOut $Text
        return (-not $Ask)
    }
    if ($env:MK_UI_SNAPSHOT) {
        Add-MkSnapshotText $Text
        if ($Ask) {
            return ($env:MK_UI_ANSWER -eq 'yes')
        }
        return $true
    }
    $buttons = [System.Windows.Forms.MessageBoxButtons]::OK
    if ($Ask) {
        $buttons = [System.Windows.Forms.MessageBoxButtons]::YesNo
    }
    $icon = [System.Windows.Forms.MessageBoxIcon]::Information
    if ($Ask) {
        $icon = [System.Windows.Forms.MessageBoxIcon]::Question
    } elseif ($Kind -eq 'warn') {
        $icon = [System.Windows.Forms.MessageBoxIcon]::Warning
    } elseif ($Kind -eq 'error') {
        $icon = [System.Windows.Forms.MessageBoxIcon]::Error
    }
    $default = [System.Windows.Forms.MessageBoxDefaultButton]::Button1
    if ($DefaultNo) {
        $default = [System.Windows.Forms.MessageBoxDefaultButton]::Button2
    }
    # 借一个置顶的隐形窗口当主人，提示才不会被别的窗口盖住。
    $owner = New-Object System.Windows.Forms.Form
    $owner.TopMost = $true
    $answer = [System.Windows.Forms.MessageBox]::Show($owner, $Text, $script:MkTitle, $buttons, $icon, $default)
    $owner.Dispose()
    return ($answer -eq [System.Windows.Forms.DialogResult]::OK -or $answer -eq [System.Windows.Forms.DialogResult]::Yes)
}


function New-MkLabel {
    param([string]$Text, [int]$Width = 400, [switch]$Bold, [switch]$Muted)
    $label = New-Object System.Windows.Forms.Label
    $label.Text = $Text
    $label.AutoSize = $true
    $label.MaximumSize = New-Object System.Drawing.Size($Width, 0)
    $label.Margin = New-Object System.Windows.Forms.Padding(0, 0, 0, 8)
    $base = [System.Drawing.SystemFonts]::MessageBoxFont
    if ($Bold) {
        $label.Font = New-Object System.Drawing.Font($base, [System.Drawing.FontStyle]::Bold)
    }
    if ($Muted) {
        $label.ForeColor = [System.Drawing.SystemColors]::GrayText
    }
    return $label
}


function New-MkForm {
    param([string]$Title)
    $form = New-Object System.Windows.Forms.Form
    $form.Text = $Title
    $form.Font = [System.Drawing.SystemFonts]::MessageBoxFont
    $form.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::FixedDialog
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.StartPosition = [System.Windows.Forms.FormStartPosition]::CenterScreen
    $form.AutoSize = $true
    $form.AutoSizeMode = [System.Windows.Forms.AutoSizeMode]::GrowAndShrink
    $form.Padding = New-Object System.Windows.Forms.Padding(18)
    return $form
}


function New-MkStack {
    # 一列从上往下排的容器，高度跟着内容走。
    $panel = New-Object System.Windows.Forms.TableLayoutPanel
    $panel.ColumnCount = 1
    $panel.AutoSize = $true
    $panel.AutoSizeMode = [System.Windows.Forms.AutoSizeMode]::GrowAndShrink
    $panel.Location = New-Object System.Drawing.Point(18, 18)
    return $panel
}


function Open-MkProgress {
    # 复制文件要十来秒，这段时间摆一个小窗口，免得人以为没反应又点一次。
    param([string]$Text)
    if ($script:MkQuiet) {
        return
    }
    $form = New-MkForm $script:MkTitle
    $form.ControlBox = $false
    $panel = New-MkStack
    $label = New-MkLabel $Text 320
    $label.MinimumSize = New-Object System.Drawing.Size(320, 0)
    $panel.Controls.Add($label)
    $form.Controls.Add($panel)
    $script:MkProgress = @{ Form = $form; Label = $label }
    if ($env:MK_UI_SNAPSHOT) {
        Save-MkFormImage $form 'progress'
        return
    }
    $form.TopMost = $true
    $form.Show()
    $form.Refresh()
}


function Set-MkProgress {
    param([string]$Text)
    if (-not $script:MkProgress) {
        return
    }
    $script:MkProgress.Label.Text = $Text
    if (-not $env:MK_UI_SNAPSHOT) {
        $script:MkProgress.Form.Refresh()
        [System.Windows.Forms.Application]::DoEvents()
    }
}


function Close-MkProgress {
    if (-not $script:MkProgress) {
        return
    }
    $script:MkProgress.Form.Close()
    $script:MkProgress.Form.Dispose()
    $script:MkProgress = $null
}


function Show-MkPairDialog {
    # 填配对码的小窗口。连上了返回 $true，人把窗口关掉返回 $false。
    # Server 为空（包里没有写服务器地址）时多一个地址输入框。
    param($Ctx, [string]$Server)
    $state = @{ Paired = $false }
    $normal = [System.Drawing.SystemColors]::ControlText
    $warn = [System.Drawing.Color]::FromArgb(176, 32, 32)

    $form = New-MkForm '连接脉客星球'
    $panel = New-MkStack
    $panel.Controls.Add((New-MkLabel '把脉客星球网页上的配对码填在下面，然后点「连接」。'))
    $panel.Controls.Add((New-MkLabel '配对码' -Bold))

    $codeBox = New-Object System.Windows.Forms.TextBox
    $codeBox.Width = 400
    $codeBox.MaxLength = 16
    $codeBox.CharacterCasing = [System.Windows.Forms.CharacterCasing]::Upper
    $codeBox.Font = New-Object System.Drawing.Font([System.Drawing.SystemFonts]::MessageBoxFont.FontFamily, 16)
    $codeBox.Margin = New-Object System.Windows.Forms.Padding(0, 0, 0, 6)
    $panel.Controls.Add($codeBox)
    $panel.Controls.Add((New-MkLabel '配对码在脉客星球网页下载安装包的那一页上，10 分钟内有效。' -Muted))

    $serverBox = $null
    if (-not $Server) {
        $panel.Controls.Add((New-MkLabel '服务器地址' -Bold))
        $serverBox = New-Object System.Windows.Forms.TextBox
        $serverBox.Width = 400
        $serverBox.Margin = New-Object System.Windows.Forms.Padding(0, 0, 0, 6)
        $panel.Controls.Add($serverBox)
        $panel.Controls.Add((New-MkLabel '给你安装包的人会告诉你这个地址，一般以 https:// 开头。' -Muted))
    }

    $button = New-Object System.Windows.Forms.Button
    $button.Text = '连接'
    $button.Size = New-Object System.Drawing.Size(120, 36)
    $button.Margin = New-Object System.Windows.Forms.Padding(0, 8, 0, 10)
    $panel.Controls.Add($button)

    $status = New-MkLabel ' '
    $status.MinimumSize = New-Object System.Drawing.Size(400, 0)
    $panel.Controls.Add($status)
    $form.Controls.Add($panel)
    $form.AcceptButton = $button

    $connect = {
        $code = $codeBox.Text.Trim()
        $address = $Server
        if ($serverBox) {
            $address = $serverBox.Text.Trim()
        }
        if (-not $code) {
            $status.ForeColor = $warn
            $status.Text = '先把配对码填上。'
            return
        }
        if (-not $address) {
            $status.ForeColor = $warn
            $status.Text = '先把服务器地址填上。'
            return
        }
        $button.Enabled = $false
        $status.ForeColor = $normal
        $status.Text = '正在连接，请稍等……'
        $form.Refresh()
        $result = Invoke-MkPair $Ctx $code $address
        if ($result.Ok) {
            $state.Paired = $true
            $form.Close()
            return
        }
        $status.ForeColor = $warn
        $status.Text = $result.Message
        $button.Enabled = $true
    }
    $button.Add_Click($connect)

    if ($env:MK_UI_SNAPSHOT) {
        # 自动化测试：先画一张刚打开的样子；给了配对码就照人点「连接」那样走一遍，没连上再画一张带原因的。
        if ($env:MK_UI_CODE) {
            $codeBox.Text = $env:MK_UI_CODE
            if ($serverBox -and $env:MK_UI_SERVER) {
                $serverBox.Text = $env:MK_UI_SERVER
            }
        }
        Save-MkFormImage $form 'pair'
        if ($env:MK_UI_CODE) {
            Invoke-MkClick $button
            if (-not $state.Paired) {
                Save-MkFormImage $form 'pair-failed'
            }
        }
        $form.Dispose()
        return $state.Paired
    }

    # 网页上点下载时已经把配对码复制好了：剪贴板里是配对码的样子就直接填上。
    try {
        $clip = [System.Windows.Forms.Clipboard]::GetText()
        if ($clip -and $clip.Trim() -match '^[A-Za-z0-9]{4}-?[A-Za-z0-9]{4}$') {
            $codeBox.Text = $clip.Trim().ToUpper()
        }
    } catch {
    }
    $form.Add_Shown({
        $form.TopMost = $true
        $form.Activate()
        $form.TopMost = $false
        if ($codeBox.Text -and -not $serverBox) {
            [void]$button.Focus()
        } elseif ($codeBox.Text) {
            [void]$serverBox.Focus()
        } else {
            [void]$codeBox.Focus()
        }
    })
    [void]$form.ShowDialog()
    $form.Dispose()
    return $state.Paired
}
