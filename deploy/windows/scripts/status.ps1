# 脉客助手的状态窗口（契约第 24.5 节）：看它在不在运行、连没连上，以及启动、停止、重新配对、打开日志目录、卸载。
#
# 开始菜单里的「脉客助手」打开的就是它。
# 自动化用：status.ps1 -Quiet [-Action start|stop]，不弹窗口，先做指定的动作，再把状态一行一行写到标准输出。

param(
    [switch]$Quiet,
    [string]$Action = ''
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
$script:MkQuiet = [bool]$Quiet


function Show-MkStatusWindow {
    param($Ctx)
    $form = New-MkForm $script:MkTitle
    $form.MinimizeBox = $true
    $panel = New-MkStack

    $table = New-Object System.Windows.Forms.TableLayoutPanel
    $table.ColumnCount = 2
    $table.AutoSize = $true
    $table.AutoSizeMode = [System.Windows.Forms.AutoSizeMode]::GrowAndShrink
    $table.Margin = New-Object System.Windows.Forms.Padding(0, 0, 0, 10)
    $panel.Controls.Add($table)

    $note = New-MkLabel ' ' 560
    $note.MinimumSize = New-Object System.Drawing.Size(560, 0)
    $panel.Controls.Add($note)

    $buttons = New-Object System.Windows.Forms.FlowLayoutPanel
    $buttons.AutoSize = $true
    $buttons.AutoSizeMode = [System.Windows.Forms.AutoSizeMode]::GrowAndShrink
    $buttons.WrapContents = $false
    $panel.Controls.Add($buttons)
    $made = @{}
    foreach ($name in @('启动', '停止', '重新配对', '打开日志目录', '卸载')) {
        $button = New-Object System.Windows.Forms.Button
        $button.Text = $name
        $button.AutoSize = $true
        $button.MinimumSize = New-Object System.Drawing.Size(88, 34)
        $button.Margin = New-Object System.Windows.Forms.Padding(0, 0, 8, 0)
        $buttons.Controls.Add($button)
        $made[$name] = $button
    }
    $form.Controls.Add($panel)

    $shown = @{ Text = '' }
    $refresh = {
        $status = Get-MkStatus $Ctx
        $lines = @(Get-MkStatusLines $status $Ctx)
        $text = ($lines | ForEach-Object { $_.Label + '=' + $_.Value }) -join "`n"
        # 每 5 秒问一次状态，内容没变就不重画，窗口不会闪。
        if ($text -ne $shown.Text) {
            $shown.Text = $text
            $table.SuspendLayout()
            foreach ($old in @($table.Controls)) {
                $old.Dispose()
            }
            $table.Controls.Clear()
            $row = 0
            foreach ($line in $lines) {
                $label = New-MkLabel $line.Label 140 -Muted
                $label.Margin = New-Object System.Windows.Forms.Padding(0, 0, 16, 8)
                $value = New-MkLabel $line.Value 420
                $table.Controls.Add($label, 0, $row)
                $table.Controls.Add($value, 1, $row)
                $row += 1
            }
            $table.ResumeLayout()
        }
        $running = [bool]($status -and $status.running)
        $made['启动'].Enabled = -not $running
        $made['停止'].Enabled = $running
    }

    $made['启动'].Add_Click({
        $note.Text = '正在启动……'
        $form.Refresh()
        $note.Text = Start-MkIfPaired $Ctx
        & $refresh
    })
    $made['停止'].Add_Click({
        $note.Text = '正在停止，最多要等十几秒……'
        $form.Refresh()
        [void](Stop-MkRunner $Ctx)
        $note.Text = '已经停止。停止以后不会再替你发内容，直到再点「启动」或者重启电脑。'
        & $refresh
    })
    $made['重新配对'].Add_Click({
        $ask = '重新配对要用脉客星球网页上新的配对码。连上以后，这台电脑会换成新的连接。继续吗？'
        if (-not (Show-MkMessage $ask -Ask)) {
            return
        }
        $before = Get-MkStatus $Ctx
        $address = Get-MkServerFile $Ctx
        if (-not $address -and $before) {
            $address = [string]$before.server
        }
        [void](Stop-MkRunner $Ctx)
        $paired = Show-MkPairDialog $Ctx $address
        # 配对成功就用新的连接启动；没成功而原来在运行的，照原样再启动起来。
        if ($paired -or ($before -and $before.running)) {
            $note.Text = Start-MkIfPaired $Ctx
        }
        if ($paired) {
            $note.Text = '已经用新的配对码连上了。'
        }
        & $refresh
    })
    $made['打开日志目录'].Add_Click({
        [void][System.IO.Directory]::CreateDirectory($Ctx.Logs)
        Start-Process -FilePath 'explorer.exe' -ArgumentList (ConvertTo-MkArgument $Ctx.Logs)
    })
    $made['卸载'].Add_Click({
        $target = Join-Path $Ctx.Install 'scripts\uninstall.ps1'
        $arguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File {0}' -f (ConvertTo-MkArgument $target)
        Start-Process -FilePath $Ctx.PowerShell -ArgumentList $arguments -WindowStyle Hidden
        $form.Close()
    })

    & $refresh
    if ($env:MK_UI_SNAPSHOT) {
        # 自动化测试：MK_UI_CLICK 写按钮上的字，就照人点那个按钮走一遍，再把窗口画下来。
        if ($env:MK_UI_CLICK -and $made.ContainsKey($env:MK_UI_CLICK)) {
            Invoke-MkClick $made[$env:MK_UI_CLICK]
        }
        if (-not $form.IsDisposed) {
            Save-MkFormImage $form 'status'
            $form.Dispose()
        }
        return
    }
    $timer = New-Object System.Windows.Forms.Timer
    $timer.Interval = 5000
    $timer.Add_Tick($refresh)
    $form.Add_Shown({
        $form.Activate()
        $timer.Start()
    })
    [void]$form.ShowDialog()
    $timer.Stop()
    $timer.Dispose()
    $form.Dispose()
}


try {
    # 不停在程序目录里，卸载和升级时这个目录才删得掉。PowerShell 自己的当前位置和进程的工作目录是两回事，都要挪开。
    Set-Location -LiteralPath ([System.IO.Path]::GetTempPath())
    [Environment]::CurrentDirectory = [System.IO.Path]::GetTempPath()
    $ctx = Get-MkContext (Split-Path -Parent $PSScriptRoot)
    if ($Quiet) {
        $said = ''
        if ($Action -eq 'start') {
            $said = Start-MkIfPaired $ctx
        } elseif ($Action -eq 'stop') {
            [void](Stop-MkRunner $ctx)
        } elseif ($Action) {
            throw ('不认识的动作：{0}（只有 start 和 stop）' -f $Action)
        }
        $status = Get-MkStatus $ctx
        foreach ($line in @(Get-MkStatusLines $status $ctx)) {
            Write-MkOut ('{0}：{1}' -f $line.Label, $line.Value)
        }
        if ($said) {
            Write-MkOut $said
        }
        if (-not $status) {
            $script:MkExit = 1
        }
    } else {
        Initialize-MkUi
        Show-MkStatusWindow $ctx
    }
} catch {
    $script:MkExit = 1
    try {
        [void](Show-MkMessage ('打不开脉客助手的状态：{0}' -f $_.Exception.Message) 'error')
    } catch {
        Write-MkOut ('打不开脉客助手的状态：{0}' -f $_.Exception.Message)
    }
}
exit $script:MkExit
