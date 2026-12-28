[CmdletBinding()]
param(
    [switch]$PullModel,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Continue'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Ok([string]$Message) {
    Write-Host "    OK  $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "    !   $Message" -ForegroundColor Yellow
}

function Resolve-Docker {
    $cmd = Get-Command docker -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }

    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin\docker.exe')
    )
    if ($env:ProgramFiles) {
        $candidates += (Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe')
    }
    foreach ($path in $candidates) {
        if ($path -and (Test-Path $path)) {
            $env:PATH = "$(Split-Path $path);$env:PATH"
            return $path
        }
    }
    return $null
}

function Resolve-DockerDesktop {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe')
    )
    if ($env:ProgramFiles) {
        $candidates += (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe')
    }
    foreach ($path in $candidates) {
        if ($path -and (Test-Path $path)) { return $path }
    }
    return $null
}

function Get-OllamaTags {
    try {
        return (Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3)
    } catch {
        return $null
    }
}

function Get-NormalizedModelName([string]$Name) {
    if ($Name -match ':') { return $Name }
    return ($Name + ':latest')
}

$DockerExe = Resolve-Docker
if (-not $DockerExe) {
    Write-Host "未找到 docker.exe，请先安装 Docker Desktop。" -ForegroundColor Red
    exit 1
}

function Test-DockerEngine {
    & $DockerExe info --format "{{.ServerVersion}}" *> $null
    return ($LASTEXITCODE -eq 0)
}

# ------------------------------------------------------------------ 1. Docker
Write-Step "1/5 检查 Docker 引擎"
if (-not (Test-DockerEngine)) {
    $desktop = Resolve-DockerDesktop
    if (-not $desktop) {
        Write-Host "未找到 Docker Desktop，请先安装并启动一次 Docker Desktop。" -ForegroundColor Red
        exit 1
    }
    Write-Host "    Docker 未运行，正在启动 Docker Desktop（首次启动可能需要 30～60 秒）..."
    Start-Process -FilePath $desktop

    $ready = $false
    for ($i = 0; $i -lt 90; $i++) {
        Start-Sleep -Seconds 2
        if (Test-DockerEngine) { $ready = $true; break }
        if (($i + 1) % 15 -eq 0) { Write-Host "    等待 Docker 引擎..." }
    }
    if (-not $ready) {
        Write-Host "Docker 引擎在 180 秒内未就绪，请查看 Docker Desktop 状态后重试。" -ForegroundColor Red
        exit 1
    }
}
Write-Ok "Docker 引擎已就绪"

& $DockerExe compose version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "当前 Docker 未提供 compose 插件，请更新 Docker Desktop。" -ForegroundColor Red
    exit 1
}

# ------------------------------------------------------------------ 2. Ollama
Write-Step "2/5 检查 Ollama"
$ollamaCli = $null
$ollamaCmd = Get-Command ollama -ErrorAction SilentlyContinue
if ($ollamaCmd) { $ollamaCli = $ollamaCmd.Source }
$ollamaCandidate = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
if (-not $ollamaCli -and (Test-Path $ollamaCandidate)) { $ollamaCli = $ollamaCandidate }
$ollamaApp = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama app.exe'

$tags = Get-OllamaTags
if (-not $tags) {
    if (Test-Path $ollamaApp) {
        Write-Host "    Ollama 未运行，正在启动..."
        Start-Process -FilePath $ollamaApp
    } elseif ($ollamaCli) {
        Write-Host "    Ollama 未运行，正在启动 serve..."
        Start-Process -FilePath $ollamaCli -ArgumentList 'serve' -WindowStyle Hidden
    } else {
        Write-Host "未找到 Ollama，请先安装 Ollama 并拉取模型。" -ForegroundColor Red
        exit 1
    }

    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 2
        $tags = Get-OllamaTags
        if ($tags) { break }
        if (($i + 1) % 15 -eq 0) { Write-Host "    等待 Ollama..." }
    }
    if (-not $tags) {
        Write-Host "Ollama 在 120 秒内未就绪，请检查 Ollama 应用后重试。" -ForegroundColor Red
        exit 1
    }
}
Write-Ok "Ollama 已就绪"

$model = 'qwen2.5-coder:7b'
foreach ($envFile in @('.env.example', '.env')) {
    if (Test-Path $envFile) {
        foreach ($line in (Get-Content $envFile)) {
            if ($line -match '^\s*OLLAMA_MODEL\s*=\s*(.+?)\s*$') {
                $candidate = $Matches[1].Trim().Trim('"').Trim("'")
                if ($candidate) { $model = $candidate }
            }
        }
    }
}

$modelNames = @()
foreach ($item in @($tags.models)) {
    if ($item -and $item.name) {
        $modelNames += Get-NormalizedModelName ([string]$item.name)
    }
}
$modelPresent = $modelNames -contains (Get-NormalizedModelName $model)

if (-not $modelPresent) {
    $shouldPull = [bool]$PullModel
    if (-not $shouldPull) {
        $answer = Read-Host "    未找到模型 $model，是否现在执行 ollama pull 下载？(y/N)"
        $shouldPull = ($answer -match '^(?i)y(es)?$')
    }
    if (-not $shouldPull) {
        Write-Host "请先执行: ollama pull $model" -ForegroundColor Yellow
        exit 1
    }
    if (-not $ollamaCli) {
        Write-Host "未找到 ollama 命令，无法自动下载模型。" -ForegroundColor Red
        exit 1
    }
    Write-Host "    正在下载模型 $model ..."
    & $ollamaCli pull $model
    if ($LASTEXITCODE -ne 0) {
        Write-Host "模型下载失败，请检查网络或手动执行 ollama pull $model。" -ForegroundColor Red
        exit 1
    }
}
Write-Ok "模型已就绪: $model"

# ------------------------------------------------------------------ 3. 配置
Write-Step "3/5 准备配置"
if (-not (Test-Path '.env')) {
    if (Test-Path '.env.example') {
        Copy-Item '.env.example' '.env'
        Write-Ok "已根据 .env.example 创建 .env"
    } else {
        Write-Warn "未找到 .env.example，将使用 docker-compose 内置默认配置"
    }
} else {
    Write-Ok ".env 已存在"
}

# ------------------------------------------------------------------ 4. 启动
Write-Step "4/5 启动服务（首次或代码更新时会构建镜像）"
& $DockerExe compose up -d --build
if ($LASTEXITCODE -ne 0) {
    Write-Host "docker compose 启动失败，请查看上方输出。" -ForegroundColor Red
    exit 1
}

# ------------------------------------------------------------------ 5. 等待健康
Write-Step "5/5 等待 API、Ollama 和模型就绪"
$health = $null
for ($i = 0; $i -lt 90; $i++) {
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/healthz' -TimeoutSec 3
    } catch {
        $health = $null
    }
    if ($health -and $health.api -eq 'ok' -and $health.ollama -eq 'ok' -and $health.model_present -eq $true) {
        break
    }
    if (($i + 1) % 10 -eq 0) { Write-Host "    等待服务就绪..." }
    Start-Sleep -Seconds 2
}

if (-not $health -or $health.api -ne 'ok') {
    Write-Host "服务未在预期时间内就绪，请执行 docker compose ps 查看容器状态。" -ForegroundColor Red
    exit 1
}
if ($health.ollama -ne 'ok') {
    Write-Host "API 已启动，但容器无法访问 Ollama。" -ForegroundColor Yellow
    Write-Host "可尝试将宿主机 OLLAMA_HOST 设为 0.0.0.0:11434 后重启 Ollama（注意防火墙只允许本机/Docker 访问）。"
    exit 1
}
if (-not $health.model_present) {
    Write-Host "API 已启动，但 Ollama 中找不到模型 $model。" -ForegroundColor Yellow
    Write-Host "请执行: ollama pull $model"
    exit 1
}
Write-Ok "所有服务已就绪"

$url = 'http://127.0.0.1:8080'
Write-Host ""
Write-Host "CodeGuardian 已启动: $url" -ForegroundColor Green
if (-not $NoBrowser) {
    Start-Process $url
}
exit 0
