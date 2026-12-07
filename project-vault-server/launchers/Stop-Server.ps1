$ErrorActionPreference='Stop'
$key=Join-Path $env:USERPROFILE '.ssh\xiaochaling_deploy_ed25519'
& ssh.exe -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=8 -i $key ubuntu@YOUR_SERVER_IP 'cd /home/ubuntu/xiaochaling-memory-pilot && /opt/node-v24.18.0-linux-x64/bin/node src/control.mjs stop'
if($LASTEXITCODE -ne 0){throw '停止未确认，请保留错误；没有强制关闭任何进程。'}
Write-Output '服务器资料试点已正常停止，数据保留。再次双击“打开服务器资料库”即可启动。'
