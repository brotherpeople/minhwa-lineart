# 민화 선화 변환기 — Windows 설치 (설치.bat 이 부른다).
# 하는 일: 이전 버전을 먼저 지우고(모델·설정은 기본으로 남김, uninstall.ps1), 변환 엔진(ComfyUI 포터블 + GGUF 노드)과
# 프로그램 창 부품을 사용자 폴더에 설치한 뒤, 바로가기와 "설정 → 앱 → 설치된 앱" 등록(제거용)을 만든다.
# 변환 엔진(약 2GB)은 버전이 같으면 남겨 두고 다시 받지 않는다. 오래 걸리는 단계는 지난 시간을 계속 보여 준다.
# 관리자 권한이 필요 없다. 모델은 여기서 받지 않는다: 프로그램을 열고 "모델" 에서 이 PC 가 돌릴 수 있는 것만 받는다.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Name = '민화 선화 변환기'
$Src = Split-Path -Parent $MyInvocation.MyCommand.Path          # ...\payload
$Base = Join-Path $env:LOCALAPPDATA 'MinhwaLineart'               # 모델·기록도 여기 (klein_server.data_dir)
$Prog = Join-Path $Base 'program'                                 # program\app (화면·서버), program\engine (ComfyUI 포터블)
$Engine = Join-Path $Prog 'engine'
$Dl = Join-Path $Base 'download'

$Version = if (Test-Path (Join-Path $Src 'version.txt')) { (Get-Content (Join-Path $Src 'version.txt') -Raw).Trim() } else { 'dev' }
$RegKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\MinhwaLineart'
$ComfyTag = 'v0.48.0'
$GgufCommit = '6ea2651e7df66d7585f6ffee804b20e92fb38b8a'          # city96/ComfyUI-GGUF (UnetLoaderGGUF)

function Fail($msg) {
    Write-Host ''
    Write-Host "설치하지 못했습니다: $msg" -ForegroundColor Red
    exit 1
}

$T0 = Get-Date
function Get-Elapsed($t) { $s = [int]((Get-Date) - $t).TotalSeconds; '{0}분 {1:00}초' -f [math]::Floor($s / 60), ($s % 60) }
function Step($text) {
    $Host.UI.RawUI.WindowTitle = "$Name 설치 중 - $text (창을 닫지 마세요)"
    Write-Host ''
    Write-Host "== $text" -ForegroundColor Cyan
}
function Wait-Busy($label, $isDone) {
    # 화면에 아무것도 안 나오는 긴 단계: 도는 표시와 지난 시간을 0.5초마다 고쳐 쓴다 (멈춘 줄 알고 끄지 않게)
    $t = Get-Date; $i = 0; $spin = '|/-\'
    while (-not (& $isDone)) {
        Write-Host -NoNewline ("`r   {0} {1} - {2} 지남    " -f $spin[$i % 4], $label, (Get-Elapsed $t))
        $i++; Start-Sleep -Milliseconds 500
    }
    Write-Host ("`r   {0} 끝 ({1})" -f $label, (Get-Elapsed $t)).PadRight(72)
}
function Invoke-Busy($label, $exe, $argLine) {
    # 외부 프로그램을 돌리며 Wait-Busy 로 기다린다. 경로에 빈칸이 있을 수 있어 $argLine 에 따옴표를 직접 넣는다.
    $log = Join-Path $Dl 'step.log'
    $p = Start-Process -FilePath $exe -ArgumentList $argLine -NoNewWindow -PassThru -RedirectStandardOutput "$log.out" -RedirectStandardError $log
    $null = $p.Handle   # 끝난 뒤 ExitCode 를 읽으려면 미리 잡아 둬야 한다
    Wait-Busy $label { $p.HasExited }
    $p.WaitForExit()
    if ($p.ExitCode -ne 0) { Get-Content $log -Tail 5 -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "   $_" } }
    return $p.ExitCode
}
function Get-Sha256($path) {
    $ps = [powershell]::Create().AddScript({ param($f) (Get-FileHash -Algorithm SHA256 $f).Hash }).AddArgument($path)
    $h = $ps.BeginInvoke()
    Wait-Busy '받은 파일 확인 중' { $h.IsCompleted }
    $r = $ps.EndInvoke($h); $ps.Dispose()
    return "$r".ToLower()
}

function Get-File($url, $out, $size, $sha) {
    # curl.exe 로 받는다. 끊기면 이어받기(-C -)로 다시 시도. 크기·SHA256 이 맞아야 통과.
    if ((Test-Path $out) -and $size -and (Get-Item $out).Length -eq $size) { } else {
        Write-Host '   (아래 숫자가 계속 바뀌면 받는 중입니다. 왼쪽이 받은 비율(%), 오른쪽 끝이 남은 시간입니다)'
        for ($i = 1; $i -le 5; $i++) {
            & curl.exe -L --fail --retry 3 -C - -o $out $url
            if ($LASTEXITCODE -eq 0) { break }
            if ($i -eq 5) { Fail "내려받지 못했습니다 ($url). 인터넷 연결을 확인하고 설치.bat 을 다시 실행해 주세요 (받은 부분부터 이어받습니다)." }
            Write-Host "   다시 시도합니다 ($i/5)..."
            Start-Sleep -Seconds 5
        }
    }
    if ($sha) {
        $h = Get-Sha256 $out
        if ($h -ne $sha) { Remove-Item $out -Force; Fail "받은 파일이 손상되었습니다. 설치.bat 을 다시 실행해 주세요." }
    }
}

$Host.UI.RawUI.WindowTitle = "$Name 설치 중 (창을 닫지 마세요)"
Write-Host "== $Name $Version 설치" -ForegroundColor Cyan
Write-Host '   처음 설치는 인터넷 속도에 따라 15~40분 걸립니다. 다시 설치할 때는 몇 분이면 됩니다.'
Write-Host '   화면이 한동안 그대로여도 멈춘 것이 아닙니다. 끝났다는 초록 글씨가 나올 때까지 이 창을 닫지 마세요.' -ForegroundColor Yellow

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

# ---- 1. 이전 버전 정리 ----------------------------------------------------------
Step '1/5 이전 버전 정리'
$py = Join-Path $Engine 'python_embeded\python.exe'
$EngineTag = "$ComfyTag $Asset"
$EngineTagFile = Join-Path $Engine 'minhwa-engine.txt'
if (Test-Path $Base) {
    $old = Join-Path $Prog 'version.txt'
    $oldVer = if (Test-Path $old) { (Get-Content $old -Raw).Trim() } else { '' }
    if (Test-Path $Prog) { Write-Host "   이전 버전$(if ($oldVer) { "($oldVer)" })이 설치되어 있습니다. 지우고 $Version 을(를) 새로 설치합니다." }
    Write-Host '   내려받은 모델과 프롬프트 설정은 남겨 두면 새 버전에서 그대로 씁니다.'
    $ans = Read-Host '   모델과 설정까지 모두 지우고 처음부터 설치할까요? 지우려면 y, 남기려면 그냥 Enter'
    $wipe = $ans -match '^\s*(y|yes|ㅛ|예|네)\s*$'
    $tag = if (Test-Path $EngineTagFile) { (Get-Content $EngineTagFile -Raw).Trim() } else {
        # v1.5 이전 설치에는 표시 파일이 없다: ComfyUI 자체 버전 파일로 본다
        $vf = Join-Path $Engine 'ComfyUI\comfyui_version.py'
        if ((Test-Path $vf) -and ((Get-Content $vf -Raw) -match '__version__\s*=\s*"([^"]+)"') -and "v$($Matches[1])" -eq $ComfyTag) { $EngineTag } else { '' } }
    $keep = (-not $wipe) -and (Test-Path $py) -and ($tag -eq $EngineTag)
    & (Join-Path $Src 'uninstall.ps1') -FromInstaller -All:$wipe -KeepEngine:$keep
    if ($wipe) { Write-Host '   모두 지웠습니다.' }
    elseif ($keep) { Write-Host '   이전 버전을 지웠습니다 (모델·설정과, 같은 버전인 변환 엔진은 남김).' }
    else { Write-Host '   이전 버전을 지웠습니다 (모델·설정은 남김).' }
} else {
    Write-Host '   처음 설치입니다.'
}

New-Item -ItemType Directory -Force $Base, $Prog, $Dl | Out-Null
$drive = (Get-Item $Base).PSDrive
$freeGb = [math]::Round($drive.Free / 1GB)
$needGb = if (Test-Path $py) { 2 } else { 12 }
if ($freeGb -lt $needGb) { Fail "디스크 공간이 부족합니다 (필요 약 ${needGb}GB, 남은 공간 ${freeGb}GB)." }

# ---- 1. 변환 엔진 (ComfyUI 포터블) --------------------------------------------
Step "2/5 변환 엔진 (ComfyUI $ComfyTag, 약 2GB)"
if (Test-Path $py) {
    Write-Host '   같은 버전이 이미 있어 그대로 씁니다.'
} else {
    $arc = Join-Path $Dl $Asset
    Get-File "https://github.com/Comfy-Org/ComfyUI/releases/download/$ComfyTag/$Asset" $arc $AssetSize $AssetSha
    $tmp = Join-Path $Dl 'extract'
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
    New-Item -ItemType Directory -Force $tmp | Out-Null
    $rc = Invoke-Busy '압축 푸는 중 (보통 3~10분)' "$env:SystemRoot\System32\tar.exe" "-xf `"$arc`" -C `"$tmp`""
    if ($rc -ne 0) {
        # 오래된 Windows 의 tar 는 7z 를 못 푼다 → 7-Zip 공식 단독 실행 파일로 푼다
        Remove-Item -Recurse -Force $tmp; New-Item -ItemType Directory -Force $tmp | Out-Null
        $7z = Join-Path $Dl '7zr.exe'
        Get-File 'https://www.7-zip.org/a/7zr.exe' $7z $null $null
        $rc = Invoke-Busy '압축 푸는 중 (보통 3~10분)' $7z "x `"$arc`" `"-o$tmp`" -y"
        if ($rc -ne 0) { Fail '변환 엔진 압축을 풀지 못했습니다.' }
    }
    $inner = Get-ChildItem $tmp -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'python_embeded') } | Select-Object -First 1
    if (-not $inner) { Fail '변환 엔진 압축 안에서 python_embeded 를 찾지 못했습니다.' }
    if (Test-Path $Engine) { Remove-Item -Recurse -Force $Engine }
    Move-Item $inner.FullName $Engine
    Remove-Item -Recurse -Force $tmp
    Remove-Item -Force $arc   # 압축 파일(약 2GB)은 지운다
}
Set-Content -Path $EngineTagFile -Value $EngineTag -Encoding ASCII   # 다음 설치 때 같은 버전인지 본다

# ---- 2. GGUF 노드 + 프로그램 창 부품 -------------------------------------------
Step '3/5 GGUF 노드와 프로그램 창 부품'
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
$req = Join-Path $gguf 'requirements.txt'
$rc = Invoke-Busy '부품 설치 중 (보통 1~3분)' $py "-s -m pip install --disable-pip-version-check --no-warn-script-location -q -r `"$req`" `"pywebview>=6`" psutil"
if ($rc -ne 0) { Fail '부품을 설치하지 못했습니다 (인터넷 연결 확인 후 다시 실행).' }

# ---- 3. 프로그램 ----------------------------------------------------------------
Step '4/5 프로그램'
$App = Join-Path $Prog 'app'
Copy-Item -Recurse (Join-Path $Src 'app') $App
$ico = Join-Path $App 'icon.ico'   # app.py 가 창 아이콘으로 쓴다
& $py -s -c "from PIL import Image; Image.open(r'$(Join-Path $Src 'icon.png')').save(r'$ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"

# ---- 4. 바로가기 ----------------------------------------------------------------
Step '5/5 바로가기와 제거 등록'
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
# 제거: "설정 → 앱 → 설치된 앱" 과 시작 메뉴에서 (관리자 권한 없이 현재 사용자에만 등록)
$un = Join-Path $Prog 'uninstall.ps1'
Copy-Item (Join-Path $Src 'uninstall.ps1') $un
$ps1 = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$unArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$un`""
$s = $sh.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) "$Name 제거.lnk"))
$s.TargetPath = $ps1; $s.Arguments = $unArgs; $s.IconLocation = $ico; $s.Description = "$Name 을(를) 지웁니다"; $s.Save()
New-Item -Force $RegKey | Out-Null
foreach ($kv in @{ DisplayName = $Name; DisplayVersion = $Version; Publisher = 'minhwa-lineart'; DisplayIcon = $ico
                   InstallLocation = $Base; UninstallString = "`"$ps1`" $unArgs" }.GetEnumerator()) {
    Set-ItemProperty $RegKey $kv.Key $kv.Value
}
foreach ($k in 'NoModify', 'NoRepair') { Set-ItemProperty $RegKey $k 1 -Type DWord }
Set-ItemProperty $RegKey 'EstimatedSize' 5242880 -Type DWord   # KB, 엔진 포함 약 5GB (모델 제외)
Set-Content -Path (Join-Path $Prog 'version.txt') -Value $Version -Encoding UTF8

Write-Host ''
$Host.UI.RawUI.WindowTitle = "$Name 설치 완료"
Write-Host "설치가 끝났습니다 ($(Get-Elapsed $T0) 걸림). 바탕 화면이나 시작 메뉴의 `"$Name`" 으로 엽니다." -ForegroundColor Green
Write-Host '처음 열면 왼쪽 "모델" 에서 이 PC 가 돌릴 수 있는 모델을 내려받습니다.'
Write-Host '지울 때는 "설정 → 앱 → 설치된 앱" 이나 시작 메뉴의 "민화 선화 변환기 제거" 를 쓰세요.'
Start-Process -FilePath $pyw -ArgumentList $runArgs -WorkingDirectory $Prog
