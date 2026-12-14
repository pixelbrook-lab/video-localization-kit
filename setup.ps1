#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Workspace = (Join-Path $HOME '影视汉化工作区'),
    [string]$CodexHome = $(if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }),
    [string]$RuntimeRoot = (Join-Path $env:LOCALAPPDATA 'VLKit'),
    [string]$CacheDir = '',
    [string]$Font = 'auto',
    [switch]$Offline,
    [switch]$DownloadOnly
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitProcess -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw '请使用 Windows x64 上的 64 位 PowerShell。'
}
function Resolve-VLFilePath([string]$ItemName) {
    $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ItemName)
}
function Get-VLDigest([string]$ItemName) {
    $algorithm = [System.Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($ItemName)
    try {
        [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-','').ToLowerInvariant()
    } finally {
        $stream.Dispose()
        $algorithm.Dispose()
    }
}
function New-VLDirectory([string]$ItemName) {
    [void][System.IO.Directory]::CreateDirectory($ItemName)
}
$Workspace = Resolve-VLFilePath $Workspace
$RuntimeRoot = Resolve-VLFilePath $RuntimeRoot
$CodexHome = Resolve-VLFilePath $CodexHome
if (!$CacheDir -and (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'payload') -PathType Container)) {
    $CacheDir = Join-Path $PSScriptRoot 'payload'
    $Offline = $true
}
if (!$CacheDir) { $CacheDir = Join-Path $RuntimeRoot 'cache' }
$CacheDir = Resolve-VLFilePath $CacheDir
if ($Font -ne 'auto') { $Font = (Get-Item -LiteralPath $Font).FullName }
$base = [System.IO.Path]::GetFullPath($PSScriptRoot)
$manifest = Get-Content -LiteralPath (Join-Path $base 'files.json') -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($row in $manifest.files) {
    $file = [System.IO.Path]::GetFullPath((Join-Path $base $row.path))
    if (!$file.StartsWith(($base + '\'),[StringComparison]::OrdinalIgnoreCase) -or
        !(Test-Path -LiteralPath $file -PathType Leaf) -or (Get-VLDigest $file) -ne $row.sha256) {
        throw "接手包缺件或内容变化，请从完整 ZIP 重新解压。文件 $($row.path)"
    }
}
$lock = Get-Content -LiteralPath (Join-Path $base 'dependencies.lock.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$py = $lock.assets | Where-Object { $_.key -eq 'python.zip' }
$pin = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'
if ($py.sha256 -ne $pin) { throw 'Python 版本与安装器不一致。' }
$archive = Join-Path $CacheDir 'python.zip'
New-VLDirectory $CacheDir
if (Test-Path -LiteralPath $archive) {
    if ((Get-VLDigest $archive) -ne $pin) { throw "缓存校验失败，已保留文件。请换用空的 -CacheDir 或单独移开 $archive" }
} else {
    if ($Offline) { throw "离线缓存中缺少 $archive" }
    Write-Host '[1/5] 从 python.org 获取独立 Python，核对 SHA-256'
    $tempZip = Join-Path $CacheDir ('python.' + [guid]::NewGuid().ToString('N') + '.part')
    $curlPath = Join-Path $env:SystemRoot 'System32\curl.exe'
    try {
        $url = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip'
        if (Test-Path -LiteralPath $curlPath) {
            & $curlPath -q --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --retry 2 --connect-timeout 30 --max-time 600 --output $tempZip $url
            if ($LASTEXITCODE -ne 0) { throw "Python 下载未完成，curl 退出码 $LASTEXITCODE" }
        } else {
            Invoke-WebRequest -Uri $url -UseBasicParsing -OutFile $tempZip -TimeoutSec 600
        }
        if ((Get-VLDigest $tempZip) -ne $pin) { throw 'Python 下载校验失败，未运行。' }
        [IO.File]::Move($tempZip,$archive)
    } finally {
        if (Test-Path -LiteralPath $tempZip -PathType Leaf) { Remove-Item -LiteralPath $tempZip -Force }
    }
}
Write-Host '[1/5] 接手包和 Python 校验通过'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$tempParent = [System.IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
$leaf = 'vlboot-' + [guid]::NewGuid().ToString('N')
$boot = Join-Path $tempParent $leaf
if (Test-Path -LiteralPath $boot) { throw '临时目录冲突。' }
$rc = 1
try {
    [System.IO.Compression.ZipFile]::ExtractToDirectory($archive,$boot)
    $pass = @('-B','-X','utf8',(Join-Path $base 'deploy.py'),'--home',$CodexHome,'--workspace',$Workspace,'--runtime',$RuntimeRoot,'--cache',$CacheDir,'--font',$Font)
    if ($Offline) { $pass += '--offline' }
    if ($DownloadOnly) { $pass += '--download-only' }
    & (Join-Path $boot 'python.exe') @pass
    $rc = $LASTEXITCODE
} finally {
    if (Test-Path -LiteralPath $boot -PathType Container) {
        $owned = (Get-Item -LiteralPath $boot -Force)
        if ($owned.FullName -eq [IO.Path]::GetFullPath($boot) -and $owned.Parent.FullName -eq $tempParent -and
            $owned.Name -eq $leaf -and $leaf -match '^vlboot-[0-9a-f]{32}$' -and !($owned.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            Remove-Item -LiteralPath $owned.FullName -Force -Recurse
        }
    }
}
if ($rc -ne 0) { throw "接手部署未通过，退出码 $rc。上方错误给出未完成的步骤。已核验下载可复用。" }
