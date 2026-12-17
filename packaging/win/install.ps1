# 민화 선화 변환기 — Windows 설치 (설치.bat 이 부른다).
# 하는 일: 변환 엔진(ComfyUI 포터블 + GGUF 노드)과 프로그램 창 부품을 사용자 폴더에 설치하고, 바탕 화면·시작 메뉴 바로가기를 만든다.
# 관리자 권한이 필요 없다. 모델은 여기서 받지 않는다: 프로그램을 열고 "모델" 에서 이 PC 가 돌릴 수 있는 것만 받는다.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Name = '민화 선화 변환기'
$Src = Split-Path -Parent $MyInvocation.MyCommand.Path          # ...\payload
$Base = Join-Path $env:LOCALAPPDATA 'MinhwaLineart'               # 모델·기록도 여기 (klein_server.data_dir)
$Prog = Join-Path $Base 'program'                                 # program\app (화면·서버), program\engine (ComfyUI 포터블)
$Engine = Join-Path $Prog 'engine'
$Dl = Join-Path $Base 'download'

$ComfyTag = 'v0.48.0'
$GgufCommit = '6ea2651e7df66d7585f6ffee804b20e92fb38b8a'          # city96/ComfyUI-GGUF (UnetLoaderGGUF)

function Fail($msg) {
    Write-Host ''
    Write-Host "설치하지 못했습니다: $msg" -ForegroundColor Red
    exit 1
}

function Get-File($url, $out, $size, $sha) {
    # curl.exe 로 받는다. 끊기면 이어받기(-C -)로 다시 시도. 크기·SHA256 이 맞아야 통과.
    if ((Test-Path $out) -and $size -and (Get-Item $out).Length -eq $size) { } else {
        for ($i = 1; $i -le 5; $i++) {
            & curl.exe -L --fail --retry 3 -C - -o $out $url
            if ($LASTEXITCODE -eq 0) { break }
            if ($i -eq 5) { Fail "내려받지 못했습니다 ($url). 인터넷 연결을 확인하고 설치.bat 을 다시 실행해 주세요 (받은 부분부터 이어받습니다)." }
            Write-Host "   다시 시도합니다 ($i/5)..."
            Start-Sleep -Seconds 5
        }
    }
    if ($sha) {
        Write-Host '   파일 확인 중...'
        $h = (Get-FileHash -Algorithm SHA256 $out).Hash.ToLower()
        if ($h -ne $sha) { Remove-Item $out -Force; Fail "받은 파일이 손상되었습니다. 설치.bat 을 다시 실행해 주세요." }
    }
}

Write-Host "== $Name 설치"

# ---- 0. 사양 확인 -------------------------------------------------------------
if (-not [Environment]::Is64BitOperatingSystem) { Fail '64비트 Windows 가 필요합니다.' }
$ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
Write-Host "   메모리 ${ram}GB"
if ($ram -lt 15) { Fail "메모리가 16GB 이상이어야 합니다 (이 PC: ${ram}GB)." }

$smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
if (-not $smi) { Fail 'NVIDIA 그래픽 카드(와 드라이버)가 필요합니다. 그래픽 카드가 있다면 NVIDIA 드라이버를 설치한 뒤 다시 실행해 주세요.' }
$gpuLine = (& nvidia-smi.exe --query-gpu=name,memory.total,driver_version --format=csv,noheader,nounits | Select-Object -First 1)
$gpuName, $vramMb, $driver = $gpuLine -split ',\s*'
$vram = [math]::Round([double]$vramMb / 1024, 1)
Write-Host "   그래픽 카드 $gpuName (${vram}GB), 드라이버 $driver"
if ($vram -lt 7.5) { Fail "그래픽 카드 메모리가 8GB 이상이어야 합니다 (이 PC: ${vram}GB)." }

# 기본 엔진은 CUDA 13.0 (드라이버 580 이상). 드라이버가 그보다 낮으면 CUDA 12.6 판을 쓴다.
$drvMajor = [int]($driver -split '\.')[0]
if ($drvMajor -ge 580) {
    $Asset = 'ComfyUI_windows_portable_nvidia.7z'; $AssetSize = 2049102226
    $AssetSha = '66356e4e1bf2271f1198c52c6b4260ed6efbc7b606c951aac53df21ab41d3d08'
} else {
    $Asset = 'ComfyUI_windows_portable_nvidia_cu126.7z'; $AssetSize = 1940385665
    $AssetSha = '0b30c6538e235521bf38e0cf751c45fb4bc756a1e8aaae4e3115cfd8c7e50684'
    Write-Host '   (드라이버가 580 보다 낮아 CUDA 12.6 엔진을 씁니다)'
}

New-Item -ItemType Directory -Force $Base, $Prog, $Dl | Out-Null
$drive = (Get-Item $Base).PSDrive
$freeGb = [math]::Round($drive.Free / 1GB)
$py = Join-Path $Engine 'python_embeded\python.exe'
$needGb = if (Test-Path $py) { 2 } else { 12 }
if ($freeGb -lt $needGb) { Fail "디스크 공간이 부족합니다 (필요 약 ${needGb}GB, 남은 공간 ${freeGb}GB)." }

# ---- 1. 변환 엔진 (ComfyUI 포터블) --------------------------------------------
Write-Host "== 1/4 변환 엔진 (ComfyUI $ComfyTag, 약 2GB — 처음 한 번만, 인터넷 속도에 따라 10~30분)"
if (Test-Path $py) {
    Write-Host '   이미 설치되어 있어 건너뜁니다.'
} else {
    $arc = Join-Path $Dl $Asset
    Get-File "https://github.com/Comfy-Org/ComfyUI/releases/download/$ComfyTag/$Asset" $arc $AssetSize $AssetSha
    Write-Host '   압축 푸는 중 (몇 분 걸립니다)...'
    $tmp = Join-Path $Dl 'extract'
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
    New-Item -ItemType Directory -Force $tmp | Out-Null
    & "$env:SystemRoot\System32\tar.exe" -xf $arc -C $tmp 2>$null
    if ($LASTEXITCODE -ne 0) {
        # 오래된 Windows 의 tar 는 7z 를 못 푼다 → 7-Zip 공식 단독 실행 파일로 푼다
        Remove-Item -Recurse -Force $tmp; New-Item -ItemType Directory -Force $tmp | Out-Null
        $7z = Join-Path $Dl '7zr.exe'
        Get-File 'https://www.7-zip.org/a/7zr.exe' $7z $null $null
        & $7z x $arc "-o$tmp" -y | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail '변환 엔진 압축을 풀지 못했습니다.' }
    }
    $inner = Get-ChildItem $tmp -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'python_embeded') } | Select-Object -First 1
    if (-not $inner) { Fail '변환 엔진 압축 안에서 python_embeded 를 찾지 못했습니다.' }
    if (Test-Path $Engine) { Remove-Item -Recurse -Force $Engine }
    Move-Item $inner.FullName $Engine
    Remove-Item -Recurse -Force $tmp
    Remove-Item -Force $arc   # 압축 파일(약 2GB)은 지운다
}

# ---- 2. GGUF 노드 + 프로그램 창 부품 -------------------------------------------
Write-Host '== 2/4 GGUF 노드와 프로그램 창 부품'
$gguf = Join-Path $Engine 'ComfyUI\custom_nodes\ComfyUI-GGUF'
if (-not (Test-Path (Join-Path $gguf '__init__.py'))) {
    $zip = Join-Path $Dl 'gguf.zip'
    Get-File "https://github.com/city96/ComfyUI-GGUF/archive/$GgufCommit.zip" $zip $null $null
    $tmp = Join-Path $Dl 'gguf'
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
    Expand-Archive $zip $tmp
    if (Test-Path $gguf) { Remove-Item -Recurse -Force $gguf }
    Move-Item (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName $gguf
    Remove-Item -Recurse -Force $tmp, $zip
}
& $py -s -m pip install --disable-pip-version-check --no-warn-script-location -q -r (Join-Path $gguf 'requirements.txt') 'pywebview>=6' psutil
if ($LASTEXITCODE -ne 0) { Fail '부품을 설치하지 못했습니다 (인터넷 연결 확인 후 다시 실행).' }

# ---- 3. 프로그램 ----------------------------------------------------------------
Write-Host '== 3/4 프로그램'
$App = Join-Path $Prog 'app'
if (Test-Path $App) { Remove-Item -Recurse -Force $App }
Copy-Item -Recurse (Join-Path $Src 'app') $App
$ico = Join-Path $App 'icon.ico'   # app.py 가 창 아이콘으로 쓴다
& $py -s -c "from PIL import Image; Image.open(r'$(Join-Path $Src 'icon.png')').save(r'$ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"

# ---- 4. 바로가기 ----------------------------------------------------------------
Write-Host '== 4/4 바로가기'
$pyw = Join-Path $Engine 'python_embeded\pythonw.exe'
$runArgs = '-s "' + (Join-Path $App 'server\app.py') + '"'
$sh = New-Object -ComObject WScript.Shell
$links = @(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) "$Name.lnk"),
    (Join-Path ([Environment]::GetFolderPath('Programs')) "$Name.lnk")
)
foreach ($l in $links) {
    $s = $sh.CreateShortcut($l)
    $s.TargetPath = $pyw
    $s.Arguments = $runArgs
    $s.WorkingDirectory = $Prog
    $s.IconLocation = $ico
    $s.Description = '민화 사진을 선화로 바꿉니다'
    $s.Save()
}

Write-Host ''
Write-Host "설치가 끝났습니다. 바탕 화면이나 시작 메뉴의 `"$Name`" 으로 엽니다." -ForegroundColor Green
Write-Host '처음 열면 왼쪽 "모델" 에서 이 PC 가 돌릴 수 있는 모델을 내려받습니다.'
Start-Process -FilePath $pyw -ArgumentList $runArgs -WorkingDirectory $Prog
