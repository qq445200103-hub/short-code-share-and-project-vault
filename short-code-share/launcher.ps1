param([ValidateSet('start','stop','test')][string]$Action = 'start')
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
Set-Location -LiteralPath $PSScriptRoot
$taskPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $taskPython)) {
    $taskBundled = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
    if (Test-Path -LiteralPath $taskBundled) {
        $taskBasePython = $taskBundled
    } else {
        $taskCommand = Get-Command python.exe -ErrorAction SilentlyContinue
        if (!$taskCommand) { throw '未找到 Python。请安装 Python 3.12 或以上版本，安装时勾选 Add Python to PATH，然后再次启动。' }
        $taskBasePython = $taskCommand.Source
    }
    Write-Host '正在准备本项目的独立运行环境，首次启动需要联网。'
    & $taskBasePython -m venv (Join-Path $PSScriptRoot '.venv')
    if ($LASTEXITCODE -ne 0) { throw '独立运行环境创建失败。' }
    & $taskPython -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw '依赖安装失败，请检查网络后重新启动。' }
}
if ($Action -eq 'test') {
    & $taskPython -m pip install -r (Join-Path $PSScriptRoot 'requirements-test.txt')
    if ($LASTEXITCODE -ne 0) { throw '测试依赖安装失败。' }
    & $taskPython -m pytest tests -q --disable-warnings
} else {
    & $taskPython -c "import fastapi, uvicorn, multipart, aiofiles"
    if ($LASTEXITCODE -ne 0) {
        Write-Host '正在补全运行依赖，请保持网络连接。'
        & $taskPython -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
        if ($LASTEXITCODE -ne 0) { throw '运行依赖未能安装，请检查网络后重试。' }
    }
    if ($env:XCT_NO_BROWSER -eq '1') {
        & $taskPython (Join-Path $PSScriptRoot 'launcher.py') $Action --no-browser
    } else {
        & $taskPython (Join-Path $PSScriptRoot 'launcher.py') $Action
    }
}
if ($LASTEXITCODE -ne 0) { throw '操作未成功，请保留窗口中的错误内容。' }
