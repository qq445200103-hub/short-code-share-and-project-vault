$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$stateFile=Join-Path $root 'logs\tunnel.json'
if(-not(Test-Path -LiteralPath $stateFile)){Write-Output '当前没有本资料库的加密连接。';exit 0}
$saved=Get-Content -LiteralPath $stateFile -Raw|ConvertFrom-Json -DateKind String
$p=Get-Process -Id ([int]$saved.pid) -ErrorAction SilentlyContinue
if(-not $p){Write-Output '连接已关闭，服务器资料仍保留。';exit 0}
$detail=Get-CimInstance Win32_Process -Filter ('ProcessId='+[int]$saved.pid)
if($detail.Name -ne 'ssh.exe' -or -not $detail.CommandLine.Contains('localhost:3111:localhost:3110') -or -not $detail.CommandLine.Contains('ubuntu@YOUR_SERVER_IP') -or $p.StartTime.ToUniversalTime().ToString('o') -ne $saved.startedAt){throw '进程身份核对不符，没有关闭任何程序。'}
Stop-Process -Id $p.Id
Write-Output '访问连接已关闭。服务器程序继续运行，资料仍在服务器。'
