# 在桌面创建「超分扩图工具」快捷方式
# 快捷方式指向 wscript.exe + 启动工具.vbs，不会触发 SmartScreen。
$ErrorActionPreference = 'Stop'

$root    = Split-Path -Parent $MyInvocation.MyCommand.Path
$vbs     = Join-Path $root '启动工具.vbs'
$ico     = Join-Path $root '启动工具.ico'
$desktop = [Environment]::GetFolderPath('Desktop')

Write-Host ''
if (-not (Test-Path $vbs)) {
    Write-Host '  × 找不到 启动工具.vbs，请把本脚本放在工具目录里。' -ForegroundColor Red
    exit 1
}

$lnkPath = Join-Path $desktop '超分扩图工具.lnk'
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnkPath)
$sc.TargetPath       = "$env:SystemRoot\System32\wscript.exe"
$sc.Arguments        = '"' + $vbs + '"'
$sc.WorkingDirectory = $root
if (Test-Path $ico) { $sc.IconLocation = $ico + ',0' }
$sc.Description      = '壁纸超分 · 扩图工具（Real-ESRGAN + LaMa，纯 CPU）'
$sc.WindowStyle      = 7
$sc.Save()

Write-Host '  ✓ 桌面快捷方式已创建' -ForegroundColor Green
Write-Host "    $lnkPath" -ForegroundColor DarkGray

if (-not (Test-Path (Join-Path $root 'python_path.txt'))) {
    Write-Host ''
    Write-Host '  ! 还缺 python_path.txt（里面写 pythonw.exe 的完整路径）' -ForegroundColor Yellow
    Write-Host '    没有它时，启动器会回退到系统 PATH 上的 pythonw。' -ForegroundColor Yellow
}
Write-Host ''
