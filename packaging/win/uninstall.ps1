# 민화 선화 변환기 — Windows 제거.
# 혼자 실행(설정 → 앱 → 제거, 시작 메뉴 "제거"): 프로그램·엔진·바로가기를 지우고, 모델과 설정까지 지울지 묻는다 (기본: 남김).
# 설치가 부를 때(-FromInstaller): 묻지 않고 지운다. -All 이면 모델까지, -KeepEngine 이면 변환 엔진은 남긴다.
param([switch]$FromInstaller, [switch]$All, [switch]$KeepEngine)
$ErrorActionPreference = 'Stop'

$Name = '민화 선화 변환기'
$Base = Join-Path $env:LOCALAPPDATA 'MinhwaLineart'
$Prog = Join-Path $Base 'program'
$Engine = Join-Path $Prog 'engine'
$RegKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\MinhwaLineart'
Set-Location $env:TEMP   # 지울 폴더 안에 머물지 않게

function Get-SizeGb($path) {
    if (-not (Test-Path $path)) { return 0 }
    $s = (Get-ChildItem $path -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
    return [math]::Round($s / 1GB, 1)
}

if (-not $FromInstaller) {
    $Host.UI.RawUI.WindowTitle = "$Name 제거"
    Write-Host "== $Name 제거"
    if (-not (Test-Path $Base)) { Write-Host '   설치되어 있지 않습니다.'; Read-Host '창을 닫으려면 Enter 를 누르세요'; exit 0 }
    $modelsGb = Get-SizeGb (Join-Path $Base 'models')
    Write-Host '   프로그램과 변환 엔진, 바로가기를 지웁니다.'
    Write-Host "   내려받은 모델(약 ${modelsGb}GB)과 프롬프트 설정은 남겨 두면, 다시 설치할 때 그대로 씁니다."
    $ans = Read-Host '   모델과 설정까지 모두 지울까요? 지우려면 y, 남기려면 그냥 Enter'
    $All = $ans -match '^\s*(y|yes|ㅛ|예|네)\s*$'
}

# 1. 켜져 있는 프로그램과 (이 프로그램이 띄운) 변환 엔진을 끈다. 켜진 채로는 파일이 지워지지 않는다.
$running = Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($Prog, 'OrdinalIgnoreCase') }
if ($running) {
    Write-Host '   켜져 있는 프로그램을 끕니다...'
    $running | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
}

# 2. 바로가기와 "설치된 앱" 등록
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    foreach ($n in @("$Name.lnk", "$Name 제거.lnk")) {
        $l = Join-Path $dir $n
        if (Test-Path $l) { Remove-Item -Force $l }
    }
}
if (Test-Path $RegKey) { Remove-Item -Recurse -Force $RegKey }

# 3. 파일
function Remove-Dir($p) {
    if (-not (Test-Path $p)) { return }
    for ($i = 1; $i -le 5; $i++) {   # 방금 끈 프로그램이 파일을 놓을 때까지 잠깐 기다리며 다시 시도
        try { Remove-Item -Recurse -Force $p; return } catch { Start-Sleep -Seconds 2 }
    }
    Write-Host "   일부 파일을 지우지 못했습니다: $p (컴퓨터를 다시 켠 뒤 지워 주세요)" -ForegroundColor Yellow
}
if ($All) {
    Write-Host '   프로그램, 변환 엔진, 모델, 설정을 모두 지웁니다 (몇 분 걸릴 수 있습니다)...'
    Remove-Dir $Base
} else {
    if ($KeepEngine) {
        Get-ChildItem $Prog -Force -ErrorAction SilentlyContinue | Where-Object { $_.FullName -ne $Engine } | ForEach-Object { Remove-Dir $_.FullName }
    } else {
        Write-Host '   프로그램과 변환 엔진을 지웁니다 (몇 분 걸릴 수 있습니다)...'
        Remove-Dir $Prog
    }
    Remove-Dir (Join-Path $Base 'download')
}

if (-not $FromInstaller) {
    Write-Host ''
    if ($All) { Write-Host "$Name 을(를) 모두 지웠습니다." -ForegroundColor Green }
    else { Write-Host "$Name 을(를) 지웠습니다. 모델과 설정은 $Base 에 남아 있습니다." -ForegroundColor Green }
    Read-Host '창을 닫으려면 Enter 를 누르세요'
}
