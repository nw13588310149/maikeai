# maike://start 的 Windows 协议入口。
# 由安装脚本注册，只接受启动动作，不执行网页传来的其他命令。

param(
    [string]$Uri = ''
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

try {
    $ctx = Get-MkContext (Split-Path -Parent $PSScriptRoot)
    $value = [uri]$Uri
    if ($value.Scheme -ne 'maike' -or $value.Host -notin @('start', 'stop')) {
        exit 0
    }
    if ($value.Host -eq 'start') {
        [void](Start-MkIfPaired $ctx)
    } else {
        [void](Stop-MkRunner $ctx)
    }
} catch {
    Write-MkLog $ctx ('一键启动失败：{0}' -f $_.Exception.Message)
}
exit 0
