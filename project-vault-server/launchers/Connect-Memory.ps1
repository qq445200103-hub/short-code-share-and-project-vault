param([switch]$NoBrowser)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$ssh=(Get-Command ssh.exe -CommandType Application).Source
$key=Join-Path $env:USERPROFILE '.ssh\xiaochaling_deploy_ed25519'
if(-not(Test-Path -LiteralPath $key)){throw '没有找到此电脑已授权的服务器连接文件；请恢复服务器访问权限，不要复制Codex登录文件。'}
$stateFile=Join-Path $root 'logs\tunnel.json'
$url='http://localhost:3111'
$connection=Get-NetTCPConnection -State Listen -LocalPort 3111 -ErrorAction SilentlyContinue
if($connection){
  if(-not(Test-Path -LiteralPath $stateFile)){throw '3111端口已被占用，没有关闭其他程序。'}
  $saved=Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json -DateKind String
  if($connection.OwningProcess -notcontains [int]$saved.pid){throw '3111端口不属于本连接器，没有操作其他程序。'}
  $process=Get-CimInstance Win32_Process -Filter ('ProcessId='+[int]$saved.pid)
  if(-not $process -or $process.Name -ne 'ssh.exe' -or -not $process.CommandLine.Contains('localhost:3111:localhost:3110') -or -not $process.CommandLine.Contains('ubuntu@YOUR_SERVER_IP')){throw '连接进程身份不符，未操作。'}
  if((Get-Process -Id ([int]$saved.pid)).StartTime.ToUniversalTime().ToString('o') -ne $saved.startedAt){throw '连接进程启动时间不符，没有操作其他程序。'}
}
& $ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=8 -i $key ubuntu@YOUR_SERVER_IP 'cd /home/ubuntu/xiaochaling-memory-pilot && XCL_ENV=腾讯云服务器 /opt/node-v24.18.0-linux-x64/bin/node src/control.mjs start'
if($LASTEXITCODE -ne 0){throw '服务器启动未成功，请保留错误消息。'}
if(-not $connection){
  New-Item -ItemType Directory -Path (Join-Path $root 'logs') -Force | Out-Null
  $stamp=Get-Date -Format 'yyyyMMdd-HHmmss-fff'
  $info=[Diagnostics.ProcessStartInfo]::new()
  $info.FileName=$ssh
  $info.UseShellExecute=$false
  $info.CreateNoWindow=$true
  foreach($arg in @('-N','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8','-o','ExitOnForwardFailure=yes','-o','ServerAliveInterval=30','-o','ServerAliveCountMax=3','-i',$key,'-L','localhost:3111:localhost:3110','ubuntu@YOUR_SERVER_IP')){$info.ArgumentList.Add($arg)}
  $p=[Diagnostics.Process]::Start($info)
  @{pid=$p.Id;startedAt=$p.StartTime.ToUniversalTime().ToString('o');port=3111}|ConvertTo-Json|Set-Content -LiteralPath $stateFile -Encoding utf8
}
$ready=$false
for($attempt=0;$attempt -lt 35;$attempt++){
  try{$h=Invoke-RestMethod ($url+'/api/health') -TimeoutSec 2; if($h.service -eq 'xiaochaling-memory-server' -and $h.environment -eq '腾讯云服务器'){$ready=$true;break}}catch{}
  Start-Sleep -Milliseconds 200
}
if(-not $ready){throw '加密连接尚未就绪，请检查网络；没有修改网络设置。'}
Write-Output ('已连接服务器资料库：'+$url)
if(-not $NoBrowser){Start-Process $url}
