$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$key=Join-Path $env:USERPROFILE '.ssh\xiaochaling_deploy_ed25519'
$argsCommon=@('-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8','-i',$key)
$raw=& ssh.exe @argsCommon ubuntu@YOUR_SERVER_IP 'cd /home/ubuntu/xiaochaling-memory-pilot && /opt/node-v24.18.0-linux-x64/bin/node src/control.mjs backup'
if($LASTEXITCODE -ne 0){throw '服务器备份未成功，没有替换旧备份。'}
$receipt=($raw|Select-Object -Last 1)|ConvertFrom-Json
if($receipt.file -notmatch '^memory-[0-9T-]+Z\.sqlite$' -or $receipt.sha256 -notmatch '^[a-f0-9]{64}$'){throw '备份返回格式错误，未下载文件。'}
$backupDir=Join-Path $root 'backups'
New-Item -ItemType Directory -Path $backupDir -Force|Out-Null
$target=Join-Path $backupDir $receipt.file
if(Test-Path -LiteralPath $target){throw '同名备份已存在，禁止覆盖。'}
& scp.exe @argsCommon ('ubuntu@YOUR_SERVER_IP:/home/ubuntu/xiaochaling-memory-pilot/data/backups/'+$receipt.file) $target
if($LASTEXITCODE -ne 0){throw '备份下载未成功。'}
if((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant() -ne $receipt.sha256){throw '备份校验失败，请保留现场。'}
& node.exe (Join-Path $root 'scripts\verify-backup.mjs') $target $receipt.sha256
if($LASTEXITCODE -ne 0){throw '备份恢复检查未通过，请保留文件。'}
$internalDir=Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex\Backups\小茶灵记忆档案'
New-Item -ItemType Directory -Path $internalDir -Force|Out-Null
$internal=Join-Path $internalDir $receipt.file
if(Test-Path -LiteralPath $internal){throw '内置磁盘同名备份已存在，未覆盖。'}
Copy-Item -LiteralPath $target -Destination $internal
if((Get-FileHash -LiteralPath $internal -Algorithm SHA256).Hash.ToLowerInvariant() -ne $receipt.sha256){throw '内置磁盘副本校验失败。'}
$receipt|ConvertTo-Json|Set-Content -LiteralPath ($target+'.json') -Encoding utf8
$receipt|ConvertTo-Json|Set-Content -LiteralPath ($internal+'.json') -Encoding utf8
Write-Output ('备份和恢复检查通过。E盘副本：'+$target)
Write-Output ('电脑内置磁盘副本：'+$internal)
Write-Output '服务器原文件仍保留。备份未加密，不要公开分享。'
