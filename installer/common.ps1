# Local AI Creative Studio - funzioni comuni di installazione/aggiornamento.
# Compatibile con Windows PowerShell 5.1 (preinstallato su Windows 10/11). Nessun privilegio amministrativo richiesto.
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$script:AppRoot = Split-Path -Parent $PSScriptRoot
$script:LacsHome = if ($env:LACS_HOME) { $env:LACS_HOME } else { Join-Path $env:LOCALAPPDATA 'LocalAICreativeStudio' }
$script:Lock = $null

function Write-Info($msg)  { Write-Host "  $msg" }
function Write-Ok($msg)    { Write-Host "  [OK] $msg" -ForegroundColor Green }
function Write-Warn2($msg) { Write-Host "  [!]  $msg" -ForegroundColor Yellow }
function Write-Step($msg)  { Write-Host ""; Write-Host "== $msg" -ForegroundColor Cyan }
function Fail($msg)        { throw "ERRORE: $msg" }

. (Join-Path $PSScriptRoot 'release_signature.ps1')

# Verifica della release prima di installare o aggiornare. La chiave pubblica viene dalla versione gia installata
# (cosi un pacchetto alterato non puo portarsi dietro una chiave falsa); alla prima installazione si usa quella del
# pacchetto e se ne mostra l'impronta, da confrontare con quella pubblicata nel README del progetto.
function Assert-ReleaseSignature {
    param([string]$InstalledRoot, [switch]$AllowUnsigned)
    $keyFile = $null
    if ($InstalledRoot -and (Test-Path (Join-Path $InstalledRoot 'installer\release_key.json'))) {
        $keyFile = Join-Path $InstalledRoot 'installer\release_key.json'
        Write-Info "Verifica della firma con la chiave della versione installata ($(Get-ReleaseKeyFingerprint $keyFile))"
    } else {
        $keyFile = Join-Path $script:AppRoot 'installer\release_key.json'
        if (-not (Test-Path $keyFile)) {
            if ($AllowUnsigned) { Write-Warn2 'Chiave di firma assente: release di sviluppo non verificata'; return }
            Fail 'Chiave di firma assente nel pacchetto: usa una release ufficiale (o -ConsentiNonFirmata per una copia di sviluppo)'
        }
        Write-Info "Prima installazione: chiave del pacchetto, impronta $(Get-ReleaseKeyFingerprint $keyFile)"
    }
    $r = Test-ReleaseSignature -Root $script:AppRoot -KeyFile $keyFile
    if ($r.Ok) { Write-Ok "Release $($r.Version) firmata e integra ($($r.Files) file verificati)"; return }
    if (-not $r.Signed -and $AllowUnsigned) { Write-Warn2 'Release non firmata (copia di sviluppo): verifica saltata su richiesta'; return }
    if (-not $r.Signed) { Fail 'Release non firmata: usa lo zip ufficiale oppure -ConsentiNonFirmata per una copia di sviluppo' }
    Fail "Release alterata o danneggiata ($($r.Reason)): installazione annullata. Scarica di nuovo lo zip."
}

# ---------------------------------------------------------------------------------- impostazioni e percorsi
function Get-Settings {
    $f = Join-Path $script:LacsHome 'settings.json'
    if (Test-Path $f) { return (Get-Content $f -Raw -Encoding UTF8 | ConvertFrom-Json) }
    return $null
}

function Get-DataPath([string]$kind) {
    $s = Get-Settings
    if ($s -and $s.PSObject.Properties['paths'] -and $s.paths.PSObject.Properties[$kind] -and $s.paths.$kind) {
        $p = $s.paths.$kind
    } elseif ($kind -eq 'database') {
        $p = Join-Path $script:LacsHome 'data'
    } else {
        $p = Join-Path $script:LacsHome $kind
    }
    New-Item -ItemType Directory -Force -Path $p | Out-Null
    return $p
}

function Save-SettingsPatch([hashtable]$patch) {
    $f = Join-Path $script:LacsHome 'settings.json'
    New-Item -ItemType Directory -Force -Path $script:LacsHome | Out-Null
    $cur = @{}
    if (Test-Path $f) {
        $obj = Get-Content $f -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($p in $obj.PSObject.Properties) { $cur[$p.Name] = $p.Value }
    }
    foreach ($k in $patch.Keys) {
        if ($patch[$k] -is [hashtable] -and $cur.ContainsKey($k) -and $cur[$k]) {
            $merged = @{}
            foreach ($p in $cur[$k].PSObject.Properties) { $merged[$p.Name] = $p.Value }
            foreach ($kk in $patch[$k].Keys) { $merged[$kk] = $patch[$k][$kk] }
            $cur[$k] = $merged
        } else { $cur[$k] = $patch[$k] }
    }
    $json = $cur | ConvertTo-Json -Depth 10
    [IO.File]::WriteAllText($f, $json, (New-Object Text.UTF8Encoding($false)))
}

# ---------------------------------------------------------------------------------- manifest e lock
function Get-Manifest {
    return (Get-Content (Join-Path $PSScriptRoot 'components.json') -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Expand-Profiles($manifest, [string[]]$names) {
    $out = New-Object System.Collections.Generic.List[string]
    $seen = @{}
    function _expand([string]$n) {
        if ($seen.ContainsKey($n)) { return }
        $seen[$n] = $true
        $prof = $manifest.profiles.PSObject.Properties[$n]
        if (-not $prof) { Fail "Profilo sconosciuto: $n (ammessi: $(($manifest.profiles.PSObject.Properties | ForEach-Object Name) -join ', '))" }
        foreach ($c in $prof.Value.components) {
            if ($c.StartsWith('@')) { _expand $c.Substring(1) }
            elseif (-not $out.Contains($c)) { $out.Add($c) }
        }
    }
    foreach ($n in $names) { _expand $n.Trim().ToUpper() }
    return ,$out.ToArray()
}

function Get-LockFile { return (Join-Path (Get-DataPath 'tools') 'components.lock.json') }

function Read-Lock {
    $f = Get-LockFile
    if (Test-Path $f) {
        $script:Lock = Get-Content $f -Raw -Encoding UTF8 | ConvertFrom-Json
    } else {
        $script:Lock = [pscustomobject]@{ release = ''; profiles = @(); components = [pscustomobject]@{} }
    }
    return $script:Lock
}

function Get-LockEntry([string]$id) {
    if (-not $script:Lock) { Read-Lock | Out-Null }
    $p = $script:Lock.components.PSObject.Properties[$id]
    if ($p) { return $p.Value } else { return $null }
}

function Set-LockEntry([string]$id, [hashtable]$entry) {
    if (-not $script:Lock) { Read-Lock | Out-Null }
    $entry['installed_at'] = (Get-Date).ToString('s')
    $obj = [pscustomobject]$entry
    if ($script:Lock.components.PSObject.Properties[$id]) { $script:Lock.components.$id = $obj }
    else { $script:Lock.components | Add-Member -NotePropertyName $id -NotePropertyValue $obj }
    Save-Lock
}

function Save-Lock {
    $f = Get-LockFile
    $tmp = "$f.tmp"
    [IO.File]::WriteAllText($tmp, ($script:Lock | ConvertTo-Json -Depth 12), (New-Object Text.UTF8Encoding($false)))
    Move-Item -Force $tmp $f
}

# ---------------------------------------------------------------------------------- sistema
function Test-Prerequisites([double]$needGb) {
    Write-Step 'Verifica prerequisiti'
    if ([Environment]::OSVersion.Version.Major -lt 10) { Fail 'Serve Windows 10 o 11 a 64 bit' }
    if (-not [Environment]::Is64BitOperatingSystem) { Fail 'Serve un sistema operativo a 64 bit' }
    Write-Ok ("Windows {0}" -f [Environment]::OSVersion.Version)
    if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) { Fail 'curl.exe non trovato (incluso in Windows 10 1803 e successivi)' }
    $ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
    Write-Ok "RAM: $ram GB"
    if ($ram -lt 15) { Write-Warn2 'Meno di 16 GB di RAM: usa il profilo hardware "basic" e modelli piccoli' }
    $drive = (Get-Item (Get-DataPath 'models')).PSDrive
    $free = [math]::Round($drive.Free / 1GB, 1)
    Write-Ok "Spazio libero su $($drive.Name): $free GB (stimati necessari: $needGb GB)"
    if ($free -lt ($needGb * 1.1)) { Fail "Spazio insufficiente su $($drive.Name): servono circa $needGb GB. Scegli un altro disco con -CartellaModelli" }
    foreach ($h in @('github.com', 'huggingface.co', 'pypi.org')) {
        try { $null = Invoke-WebRequest -UseBasicParsing -Method Head -Uri "https://$h" -TimeoutSec 15; Write-Ok "Rete: $h raggiungibile" }
        catch { Write-Warn2 "Rete: $h non raggiungibile ($($_.Exception.Message)). I componenti da quel sito potrebbero fallire." }
    }
}

function Get-GpuSummary {
    $res = [ordered]@{ vendor = 'none'; name = ''; vram_gb = 0; backend = 'cpu' }
    $smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
    if (-not $smi) { $cand = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'; if (Test-Path $cand) { $smi = $cand } }
    if ($smi) {
        $line = (& $smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1)
        if ($line) {
            $parts = $line.Split(',')
            $res.vendor = 'NVIDIA'; $res.name = $parts[0].Trim(); $res.vram_gb = [math]::Round([double]$parts[1] / 1024, 1); $res.backend = 'cuda'
            return [pscustomobject]$res
        }
    }
    $base = 'HKLM:\SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
    $best = $null
    Get-ChildItem $base -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -match '^\d{4}$' } | ForEach-Object {
        $p = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
        if ($p -and $p.PSObject.Properties['DriverDesc']) {
            $mem = 0
            if ($p.PSObject.Properties['HardwareInformation.qwMemorySize']) { $mem = [double]$p.'HardwareInformation.qwMemorySize' / 1GB }
            $name = $p.DriverDesc
            $dedicated = ($name -match 'RX \d|Arc\(TM\) [AB]\d{3}|Arc [AB]\d{3}|Radeon Pro')
            if ($dedicated -and (-not $best -or $mem -gt $best.vram)) { $best = @{ name = $name; vram = $mem } }
        }
    }
    if ($best) {
        $res.vendor = if ($best.name -match 'AMD|Radeon') { 'AMD' } else { 'Intel' }
        $res.name = $best.name; $res.vram_gb = [math]::Round($best.vram, 1); $res.backend = 'directml'
    }
    return [pscustomobject]$res
}

function Get-HardwareProfile($gpu) {
    $ram = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB
    if ($gpu.backend -eq 'cuda' -and $gpu.vram_gb -ge 12 -and $ram -ge 32) { return 'quality' }
    if (($gpu.backend -eq 'cuda' -and $gpu.vram_gb -ge 7.5) -or ($gpu.vram_gb -ge 8 -and $ram -ge 32)) { return 'balanced' }
    return 'basic'
}

# ---------------------------------------------------------------------------------- download verificati
function Get-FileSha256([string]$path) { return (Get-FileHash -Algorithm SHA256 -Path $path).Hash.ToLower() }

function Invoke-Download([string]$url, [string]$dest, [string]$expectedSha) {
    New-Item -ItemType Directory -Force -Path (Split-Path $dest) | Out-Null
    if ((Test-Path $dest) -and $expectedSha -and ((Get-FileSha256 $dest) -eq $expectedSha.ToLower())) {
        Write-Ok "Gia scaricato e verificato: $(Split-Path $dest -Leaf)"; return $expectedSha.ToLower()
    }
    Write-Info "Download: $url"
    $part = "$dest.part"
    & curl.exe -L --fail --retry 5 --retry-delay 3 --connect-timeout 30 -C - -o $part $url
    if ($LASTEXITCODE -ne 0) {
        # un resume su file gia completo puo restituire errore 33/416: riprova da zero
        Remove-Item -Force -ErrorAction SilentlyContinue $part
        & curl.exe -L --fail --retry 5 --retry-delay 3 --connect-timeout 30 -o $part $url
        if ($LASTEXITCODE -ne 0) { Fail "Download non riuscito ($LASTEXITCODE): $url" }
    }
    $sha = Get-FileSha256 $part
    if ($expectedSha) {
        if ($sha -ne $expectedSha.ToLower()) {
            Remove-Item -Force $part
            Fail "SHA-256 non corrispondente per $(Split-Path $dest -Leaf): atteso $expectedSha, ottenuto $sha. File eliminato."
        }
        Write-Ok "SHA-256 verificato: $(Split-Path $dest -Leaf)"
    } else {
        Write-Warn2 "Il progetto non pubblica un hash per $(Split-Path $dest -Leaf): registrato $sha (verifiche future lo useranno)"
    }
    Move-Item -Force $part $dest
    return $sha
}

function Get-GithubAsset([string]$repo, [string]$tag, [string]$pattern) {
    $api = "https://api.github.com/repos/$repo/releases/tags/$tag"
    $headers = @{ 'User-Agent' = 'LocalAICreativeStudio-Installer'; 'Accept' = 'application/vnd.github+json' }
    $rel = Invoke-RestMethod -UseBasicParsing -Uri $api -Headers $headers -TimeoutSec 60
    $asset = $rel.assets | Where-Object { $_.name -match $pattern } | Select-Object -First 1
    if (-not $asset) { Fail "Nessun file '$pattern' nella release $repo $tag" }
    $sha = $null
    if ($asset.PSObject.Properties['digest'] -and $asset.digest -and $asset.digest.StartsWith('sha256:')) { $sha = $asset.digest.Substring(7) }
    return [pscustomobject]@{ name = $asset.name; url = $asset.browser_download_url; sha256 = $sha; size = $asset.size }
}

function Get-HfSha256([string]$repo, [string]$rev, [string]$file) {
    # Per i file LFS Hugging Face espone lo SHA-256 nell'header X-Linked-Etag della risposta (prima del redirect).
    $url = "https://huggingface.co/$repo/resolve/$rev/$file"
    $headers = & curl.exe -sI --connect-timeout 30 $url
    foreach ($h in $headers) {
        if ($h -match '^(?i)x-linked-etag:\s*"?([0-9a-f]{64})"?') { return $Matches[1] }
    }
    return $null
}

function Expand-Into([string]$zip, [string]$dest) {
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    if (Test-Path $tar) {
        # tar.exe (bsdtar, incluso in Windows 10/11) e molto piu veloce di Expand-Archive su archivi da GB
        & $tar -xf $zip -C $dest
        if ($LASTEXITCODE -ne 0) { Expand-Archive -Path $zip -DestinationPath $dest -Force }
    } else {
        Expand-Archive -Path $zip -DestinationPath $dest -Force
    }
    $items = @(Get-ChildItem $dest)
    if ($items.Count -eq 1 -and $items[0].PSIsContainer) {
        # archivio con cartella radice unica: la si appiattisce
        $inner = $items[0].FullName
        Get-ChildItem -Force $inner | Move-Item -Destination $dest
        Remove-Item -Force $inner
    }
}

# ---------------------------------------------------------------------------------- strumenti di base
function Get-Uv {
    $e = Get-LockEntry 'uv'
    if ($e -and (Test-Path $e.exe)) { return $e.exe }
    $w = Get-Command uv.exe -ErrorAction SilentlyContinue
    if ($w) { return $w.Source }
    Fail 'uv non installato: esegui prima INSTALLA.bat'
}

function Invoke-Uv([string[]]$uvArgs) {
    $env:UV_CACHE_DIR = Join-Path (Get-DataPath 'cache') 'uv'
    $env:UV_PYTHON_INSTALL_DIR = Join-Path (Get-DataPath 'tools') 'python'
    $env:UV_LINK_MODE = 'copy'
    & (Get-Uv) @uvArgs
    if ($LASTEXITCODE -ne 0) { Fail "uv $($uvArgs -join ' ') non riuscito ($LASTEXITCODE)" }
}

function Get-VenvPython([string]$name) { return (Join-Path (Get-DataPath 'tools') "venvs\$name\Scripts\python.exe") }

function Invoke-AppPython([string[]]$pyArgs) {
    $py = Get-VenvPython 'app'
    if (-not (Test-Path $py)) { Fail 'Ambiente Python dell''app non installato' }
    Push-Location $script:AppRoot
    try {
        & $py @pyArgs
        if ($LASTEXITCODE -ne 0) { Fail "Comando fallito: python $($pyArgs -join ' ')" }
    } finally { Pop-Location }
}

# ---------------------------------------------------------------------------------- installazione componenti
function Install-Github([string]$id, $spec) {
    $tools = Get-DataPath 'tools'
    $cur = Get-LockEntry $id
    if ($cur -and $cur.version -eq $spec.tag -and (Test-Path $cur.exe)) { Write-Ok "$($spec.label) $($spec.tag) gia installato"; return }
    $a = Get-GithubAsset $spec.repo $spec.tag $spec.asset
    $zip = Join-Path (Get-DataPath 'cache') "downloads\$($a.name)"
    $sha = Invoke-Download $a.url $zip $a.sha256
    $dest = Join-Path $tools "$($spec.dest)\$($spec.tag)"
    Expand-Into $zip $dest
    $exe = Get-ChildItem -Recurse -Path $dest -Filter $spec.exe | Select-Object -First 1
    if (-not $exe) { Fail "Eseguibile $($spec.exe) non trovato dopo l'estrazione di $($a.name)" }
    Set-LockEntry $id @{ version = $spec.tag; path = $dest; exe = $exe.FullName; sha256 = $sha; source = $a.url; license = $spec.license
        files = @(@{ path = $exe.FullName; sha256 = (Get-FileSha256 $exe.FullName) }) }
    Write-Ok "$($spec.label) $($spec.tag) installato"
    if ($cur -and $cur.path -and (Test-Path $cur.path) -and $cur.path -ne $dest) { Write-Info "Versione precedente conservata per rollback: $($cur.path)" }
}

function Install-UvPython([string]$id, $spec) {
    Invoke-Uv @('python', 'install', $spec.version)
    Set-LockEntry $id @{ version = $spec.version; license = $spec.license }
    Write-Ok "Python $($spec.version) pronto"
}

function Install-Venv([string]$id, $spec) {
    $venv = Join-Path (Get-DataPath 'tools') "venvs\$($spec.name)"
    if (-not (Test-Path (Join-Path $venv 'Scripts\python.exe'))) { Invoke-Uv @('venv', $venv, '--python', '3.12', '--seed') }
    $py = Join-Path $venv 'Scripts\python.exe'
    Invoke-Uv @('pip', 'install', '--python', $py, '--require-hashes', '-r', (Join-Path $script:AppRoot $spec.lock))
    Set-LockEntry $id @{ version = (Get-FileSha256 (Join-Path $script:AppRoot $spec.lock)).Substring(0, 12); python = $py; path = $venv; license = $spec.license }
    Write-Ok "Ambiente '$($spec.name)' sincronizzato con $($spec.lock) (hash verificati)"
}

function Install-TorchFor([string]$py, $gpu) {
    # PyTorch nell'ambiente indicato: CUDA 12.8 per NVIDIA (anche RTX serie 50), CPU negli altri casi.
    if ($gpu -and $gpu.backend -eq 'cuda') {
        Invoke-Uv @('pip', 'install', '--python', $py, 'torch', 'torchaudio', '--index-url', 'https://download.pytorch.org/whl/cu128') | Out-Host
    } else {
        Write-Warn2 'Ambiente senza CUDA: il motore funzionera su CPU (piu lento).'
        Invoke-Uv @('pip', 'install', '--python', $py, 'torch', 'torchaudio', '--index-url', 'https://download.pytorch.org/whl/cpu') | Out-Host
    }
    return (& $py -c "import torch;print(torch.__version__)").Trim()
}

function Install-Pip([string]$id, $spec, $gpu) {
    $py = Get-VenvPython $spec.venv
    $constraint = @()
    if ($spec.PSObject.Properties['create_venv']) {
        # ambiente dedicato (es. 'tts'): dipendenze incompatibili con ComfyUI restano separate
        $venv = Join-Path (Get-DataPath 'tools') "venvs\$($spec.venv)"
        if (-not (Test-Path $py)) { Invoke-Uv @('venv', $venv, '--python', $spec.create_venv.python, '--seed') }
        if ($spec.create_venv.torch -eq 'auto') {
            $tv = Install-TorchFor $py $gpu
            $cfile = Join-Path (Get-DataPath 'cache') "torch-constraints-$($spec.venv).txt"
            $ta = (& $py -c "import torchaudio;print(torchaudio.__version__)").Trim()
            Set-Content -Path $cfile -Value @("torch==$tv", "torchaudio==$ta") -Encoding ASCII
            $constraint = @('--constraint', $cfile)
        }
    }
    if (-not (Test-Path $py)) { Fail "Ambiente '$($spec.venv)' mancante per $($spec.label)" }
    if ($spec.PSObject.Properties['lock']) {
        Invoke-Uv @('pip', 'install', '--python', $py, '--require-hashes', '-r', (Join-Path $script:AppRoot $spec.lock))
        $ver = $spec.lock
    } else {
        Invoke-Uv (@('pip', 'install', '--python', $py) + @($spec.packages) + $constraint)
        $ver = ($spec.packages -join ' ')
    }
    if ($spec.PSObject.Properties['post'] -and $spec.post -eq 'demucs-weights') {
        $env:TORCH_HOME = Join-Path (Get-DataPath 'models') 'torch'
        & $py -c "from demucs.pretrained import get_model; get_model('htdemucs')"
        if ($LASTEXITCODE -ne 0) { Write-Warn2 'Pesi Demucs non scaricati ora: verranno scaricati al primo utilizzo' }
    }
    if ($spec.PSObject.Properties['post'] -and $spec.post -eq 'chatterbox-weights') {
        $env:HF_HOME = Join-Path (Get-DataPath 'models') 'huggingface'
        & $py -c "from chatterbox.mtl_tts import ChatterboxMultilingualTTS as M; M.from_pretrained(device='cpu')"
        if ($LASTEXITCODE -ne 0) { Write-Warn2 'Pesi Chatterbox non scaricati ora: verranno scaricati al primo utilizzo' }
    }
    Set-LockEntry $id @{ version = $ver; python = $py; license = $spec.license }
    Write-Ok "$($spec.label) installato"
}

function Install-GitArchive([string]$id, $spec, $gpu) {
    $tools = Get-DataPath 'tools'
    $cur = Get-LockEntry $id
    $dest = Join-Path $tools $spec.dest
    if (-not ($cur -and $cur.version -eq $spec.ref -and (Test-Path $dest))) {
        $url = "https://github.com/$($spec.repo)/archive/$($spec.ref).zip"
        $zip = Join-Path (Get-DataPath 'cache') ("downloads\{0}-{1}.zip" -f ($spec.repo -replace '/', '_'), ($spec.ref -replace '[^\w\.-]', '_'))
        $known = if ($cur -and $cur.version -eq $spec.ref) { $cur.sha256 } else { $null }
        $sha = Invoke-Download $url $zip $known
        # preserva custom_nodes e user/ di ComfyUI durante l'aggiornamento
        $keep = @()
        if ((Test-Path $dest) -and $id -eq 'comfyui') {
            $bk = Join-Path (Get-DataPath 'cache') 'comfyui_keep'
            if (Test-Path $bk) { Remove-Item -Recurse -Force $bk }
            New-Item -ItemType Directory -Force -Path $bk | Out-Null
            foreach ($d in @('custom_nodes', 'user')) { if (Test-Path (Join-Path $dest $d)) { Move-Item (Join-Path $dest $d) $bk; $keep += $d } }
        }
        Expand-Into $zip $dest
        foreach ($d in $keep) {
            $from = Join-Path (Join-Path (Get-DataPath 'cache') 'comfyui_keep') $d
            $to = Join-Path $dest $d
            if (Test-Path $to) { Remove-Item -Recurse -Force $to }
            Move-Item $from $to
        }
    } else { $sha = $cur.sha256 }
    $entry = @{ version = $spec.ref; path = $dest; sha256 = $sha; license = $spec.license; source = "github.com/$($spec.repo)" }
    if ($spec.PSObject.Properties['venv']) {
        $venv = Join-Path $tools "venvs\$($spec.venv)"
        if (-not (Test-Path (Join-Path $venv 'Scripts\python.exe'))) { Invoke-Uv @('venv', $venv, '--python', '3.12', '--seed') }
        $py = Join-Path $venv 'Scripts\python.exe'
        $launch = @('--listen', '127.0.0.1', '--port', '8188', '--disable-auto-launch')
        switch ($gpu.backend) {
            'cuda' {
                Write-Info "PyTorch per NVIDIA ($($gpu.name)): indice cu128 (supporta anche le RTX serie 50)"
                Invoke-Uv @('pip', 'install', '--python', $py, 'torch', 'torchvision', 'torchaudio', '--index-url', 'https://download.pytorch.org/whl/cu128')
            }
            'directml' {
                Write-Warn2 "GPU $($gpu.vendor) ($($gpu.name)): backend DirectML (sperimentale, piu lento di CUDA). Da validare sul banco Ryzen/RX 6600."
                Invoke-Uv @('pip', 'install', '--python', $py, 'torch-directml', 'torchvision==0.19.1', 'torchaudio==2.4.1')
                $launch += '--directml'
            }
            default {
                Write-Warn2 'Nessuna GPU compatibile: ComfyUI funzionera su CPU (molto lento per immagini/video).'
                Invoke-Uv @('pip', 'install', '--python', $py, 'torch', 'torchvision', 'torchaudio', '--index-url', 'https://download.pytorch.org/whl/cpu')
                $launch += '--cpu'
            }
        }
        $tv = (& $py -c "import torch;print(torch.__version__)").Trim()
        $constraints = Join-Path (Get-DataPath 'cache') 'torch-constraints.txt'
        Set-Content -Path $constraints -Value ("torch==" + $tv) -Encoding ASCII
        Invoke-Uv @('pip', 'install', '--python', $py, '-r', (Join-Path $dest $spec.requirements_in_archive), '--constraint', $constraints)
        Invoke-AppPython @('-m', 'backend.app.cli', 'comfy-paths', $dest)
        $entry['python'] = $py; $entry['venv'] = $venv; $entry['torch'] = $tv; $entry['backend'] = $gpu.backend
        $entry['launch_args'] = $launch; $entry['exe'] = (Join-Path $dest 'main.py')
    }
    Set-LockEntry $id $entry
    Write-Ok "$($spec.label) installato"
}

function Install-Winget([string]$id, $spec) {
    $wg = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $wg) { Write-Warn2 "winget non disponibile: $($spec.label) va installato a mano (opzionale)"; return }
    & winget.exe install --id $spec.id -e --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne -1978335189) { Write-Warn2 "$($spec.label): winget ha restituito $LASTEXITCODE (opzionale, si prosegue)"; return }
    Set-LockEntry $id @{ version = 'winget'; license = $spec.license }
    Write-Ok "$($spec.label) installato con winget"
}

function Install-HfFile([string]$id, $spec) {
    $models = Get-DataPath 'models'
    $files = @($spec.file)
    if ($spec.PSObject.Properties['extra_files']) { $files += $spec.extra_files }
    $recorded = @()
    foreach ($f in $files) {
        if ($spec.PSObject.Properties['dest'] -and $f -eq $spec.file) { $dest = Join-Path $models ("comfyui\" + ($spec.dest -replace '/', '\')) }
        else { $dest = Join-Path $models ("{0}\{1}" -f $spec.dest_root, (Split-Path $f -Leaf)) }
        $sha = Get-HfSha256 $spec.repo $spec.rev $f
        if (-not $sha -and $f.EndsWith('.safetensors')) { Fail "Hugging Face non ha restituito lo SHA-256 di ${f}: download annullato per sicurezza" }
        $got = Invoke-Download ("https://huggingface.co/{0}/resolve/{1}/{2}" -f $spec.repo, $spec.rev, $f) $dest $sha
        $recorded += @{ path = $dest; sha256 = $got }
    }
    Set-LockEntry $id @{ version = "$($spec.repo)@$($spec.rev)"; path = $recorded[0].path; sha256 = $recorded[0].sha256; files = $recorded; license = $spec.license }
    Write-Ok "$($spec.label) installato"
}

function Start-OllamaIfNeeded {
    try { $null = Invoke-RestMethod -UseBasicParsing -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 2; return $null } catch { }
    $e = Get-LockEntry 'ollama'
    if (-not $e) { Fail 'Ollama non installato' }
    $env:OLLAMA_MODELS = Join-Path (Get-DataPath 'models') 'ollama'
    $env:OLLAMA_HOST = '127.0.0.1:11434'
    $p = Start-Process -FilePath $e.exe -ArgumentList 'serve' -WindowStyle Hidden -PassThru
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        try { $null = Invoke-RestMethod -UseBasicParsing -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 2; return $p } catch { }
    }
    Fail 'Ollama non si e avviato entro 60 secondi'
}

function Install-OllamaModel([string]$id, $spec, [string]$hwProfile) {
    $model = $spec.model
    if ($model -eq '@profile.llm') { $model = $spec.choices.$hwProfile }
    $e = Get-LockEntry 'ollama'
    Write-Info "Modello Ollama: $model (il registry Ollama verifica il digest di ogni layer)"
    & $e.exe pull $model
    if ($LASTEXITCODE -ne 0) { Fail "ollama pull $model non riuscito" }
    Set-LockEntry $id @{ version = $model; model = $model; license = $spec.license }
    Write-Ok "Modello $model pronto"
}

function Install-Components([string[]]$ids, $manifest, $gpu, [string]$hwProfile) {
    $ollamaProc = $null
    try {
        $i = 0
        foreach ($id in $ids) {
            $i++
            $prop = $manifest.components.PSObject.Properties[$id]
            if (-not $prop) { Fail "Componente sconosciuto nel manifest: $id" }
            $spec = $prop.Value
            Write-Step ("[{0}/{1}] {2}" -f $i, $ids.Count, $spec.label)
            try {
                switch ($spec.type) {
                    'github'      { Install-Github $id $spec }
                    'uv-python'   { Install-UvPython $id $spec }
                    'venv'        { Install-Venv $id $spec }
                    'pip'         { Install-Pip $id $spec $gpu }
                    'git-archive' { Install-GitArchive $id $spec $gpu }
                    'winget'      { Install-Winget $id $spec }
                    'hf'          { Install-HfFile $id $spec }
                    'ollama'      { if (-not $ollamaProc) { $ollamaProc = Start-OllamaIfNeeded }; Install-OllamaModel $id $spec $hwProfile }
                    default       { Fail "Tipo componente non gestito: $($spec.type)" }
                }
            } catch {
                if ($spec.PSObject.Properties['optional'] -and $spec.optional) { Write-Warn2 "$($spec.label) (opzionale) non installato: $($_.Exception.Message)" }
                else { throw }
            }
        }
    } finally {
        if ($ollamaProc) { Stop-Process -Id $ollamaProc.Id -ErrorAction SilentlyContinue }
    }
}

function Get-ProfilesSizeGb($manifest, [string[]]$ids) {
    $mb = 0
    foreach ($id in $ids) { if (-not (Get-LockEntry $id)) { $mb += [double]$manifest.components.$id.size_mb } }
    return [math]::Round($mb / 1024 * 1.3, 1)  # +30%: archivi temporanei e cache
}

# WebView2 Runtime: serve all'app desktop (gia presente in Windows 11 e nella maggior parte dei Windows 10).
function Test-WebView2 {
    $guid = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    $keys = @("HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$guid", "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\$guid",
              "HKCU:\Software\Microsoft\EdgeUpdate\Clients\$guid")
    foreach ($k in $keys) {
        $pv = (Get-ItemProperty -Path $k -Name pv -ErrorAction SilentlyContinue).pv
        if ($pv -and $pv -ne '0.0.0.0') { return $pv }
    }
    return $null
}

function Install-WebView2 {
    $pv = Test-WebView2
    if ($pv) { Write-Ok "WebView2 Runtime $pv presente"; return $true }
    Write-Info 'WebView2 Runtime assente: installazione dal programma ufficiale Microsoft (Evergreen bootstrapper)'
    $tmp = Join-Path $env:TEMP 'MicrosoftEdgeWebview2Setup.exe'
    try {
        Invoke-WebRequest -UseBasicParsing -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $tmp -TimeoutSec 120
        $sig = Get-AuthenticodeSignature $tmp
        if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Microsoft Corporation') {
            throw "firma digitale non valida ($($sig.Status))"
        }
        $p = Start-Process -FilePath $tmp -ArgumentList '/silent', '/install' -Wait -PassThru
        if ($p.ExitCode -ne 0) { throw "codice di uscita $($p.ExitCode)" }
    } catch {
        Write-Warn2 "WebView2 non installato ($_): lo Studio si aprira nel browser finche non lo installi"
        return $false
    } finally {
        Remove-Item -Force -ErrorAction SilentlyContinue $tmp
    }
    $pv = Test-WebView2
    if ($pv) { Write-Ok "WebView2 Runtime $pv installato"; return $true }
    Write-Warn2 'WebView2 non rilevato dopo l''installazione: lo Studio si aprira nel browser'
    return $false
}

function New-Shortcuts {
    $desktopApp = Join-Path $script:AppRoot 'bin\LACS.exe'
    $launcher = Join-Path $script:AppRoot 'bin\StudioLauncher.exe'
    if (-not (Test-Path $launcher)) { Write-Warn2 'Launcher non trovato: collegamenti non creati'; return }
    # l'app desktop (finestra propria, area di notifica) e il punto d'ingresso; senza WebView2 ripiega da sola sul launcher
    $target = if (Test-Path $desktopApp) { $desktopApp } else { $launcher }
    $shell = New-Object -ComObject WScript.Shell
    $programs = Join-Path ([Environment]::GetFolderPath('Programs')) 'Local AI Creative Studio'
    foreach ($dir in @([Environment]::GetFolderPath('Desktop'), $programs)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        $lnk = $shell.CreateShortcut((Join-Path $dir 'Local AI Creative Studio.lnk'))
        $lnk.TargetPath = $target
        $lnk.WorkingDirectory = Join-Path $script:AppRoot 'bin'
        $lnk.IconLocation = "$target,0"
        $lnk.Description = 'Workstation creativa AI locale'
        $lnk.Save()
    }
    # diagnostica: lo stesso Studio con la finestra di testo del supervisore e il browser
    $diag = $shell.CreateShortcut((Join-Path $programs 'Local AI Creative Studio (modo diagnostica).lnk'))
    $diag.TargetPath = $launcher
    $diag.WorkingDirectory = $script:AppRoot
    $diag.Description = 'Avvio con finestra di console e browser, per la diagnostica'
    $diag.Save()
    Write-Ok 'Collegamenti creati sul Desktop e nel menu Start'
}

function Register-Uninstall([string]$version) {
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\LocalAICreativeStudio'
    New-Item -Path $key -Force | Out-Null
    Set-ItemProperty $key DisplayName 'Local AI Creative Studio'
    Set-ItemProperty $key DisplayVersion $version
    Set-ItemProperty $key Publisher 'Local AI Creative Studio'
    Set-ItemProperty $key InstallLocation $script:AppRoot
    Set-ItemProperty $key UninstallString ('"{0}"' -f (Join-Path $script:AppRoot 'DISINSTALLA.bat'))
    Set-ItemProperty $key NoModify 1
    Set-ItemProperty $key NoRepair 1
}

function Write-InstallInfo([string[]]$profiles, [string]$version) {
    $info = @{ app_root = $script:AppRoot; version = $version; profiles = $profiles; updated_at = (Get-Date).ToString('s') }
    [IO.File]::WriteAllText((Join-Path $script:LacsHome 'install.json'), ($info | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
    if (-not $script:Lock) { Read-Lock | Out-Null }
    $script:Lock.release = $version
    $merged = @($script:Lock.profiles) + $profiles | Where-Object { $_ } | Sort-Object -Unique
    $script:Lock.profiles = @($merged)
    Save-Lock
}

function Stop-Studio {
    # chiusura ordinata: il supervisore (anche quello dell'app desktop) arresta backend, worker e motori
    $launcher = Join-Path $script:AppRoot 'bin\StudioLauncher.exe'
    if (Test-Path $launcher) { try { & $launcher -stop | Out-Null } catch { } }
    try { $null = Invoke-RestMethod -UseBasicParsing -Method Post -Uri 'http://127.0.0.1:8080/api/system/shutdown' -TimeoutSec 3 } catch { }
    $pidFile = Join-Path (Get-DataPath 'logs') 'launcher.pids'
    if (Test-Path $pidFile) {
        Get-Content $pidFile | ForEach-Object { if ($_ -match '^\d+$') { Stop-Process -Id ([int]$_) -Force -ErrorAction SilentlyContinue } }
        Remove-Item -Force $pidFile
    }
    Get-Process LACS, StudioLauncher -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
}
