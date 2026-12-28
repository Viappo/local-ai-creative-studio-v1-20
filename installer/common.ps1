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
    # in CI l'API anonima di GitHub ha un limite basso (403): si usa il token del job se c'e
    if ($env:GITHUB_TOKEN) { $headers['Authorization'] = "Bearer $($env:GITHUB_TOKEN)" }
    try {
        $rel = Invoke-RestMethod -UseBasicParsing -Uri $api -Headers $headers -TimeoutSec 60
    } catch {
        # alcune release (es. le build giornaliere di FFmpeg) vengono cancellate dopo poche settimane: si usa la
        # release "latest" dello stesso progetto, con lo stesso nome di file atteso e l'impronta pubblicata
        $code = $null; try { $code = [int]$_.Exception.Response.StatusCode } catch { }
        if ($code -ne 404) { throw }
        Write-Warn2 "Release $repo $tag non piu disponibile: uso l'ultima pubblicata"
        try {
            $rel = Invoke-RestMethod -UseBasicParsing -Uri "https://api.github.com/repos/$repo/releases/tags/latest" -Headers $headers -TimeoutSec 60
        } catch {
            $rel = Invoke-RestMethod -UseBasicParsing -Uri "https://api.github.com/repos/$repo/releases/latest" -Headers $headers -TimeoutSec 60
        }
    }
    $asset = $rel.assets | Where-Object { $_.name -match $pattern } | Select-Object -First 1
    if (-not $asset) { Fail "Nessun file '$pattern' nella release $repo $tag" }
    $sha = $null
    if ($asset.PSObject.Properties['digest'] -and $asset.digest -and $asset.digest.StartsWith('sha256:')) { $sha = $asset.digest.Substring(7) }
    return [pscustomobject]@{ name = $asset.name; url = $asset.browser_download_url; sha256 = $sha; size = $asset.size }
}

function Get-HfSha256([string]$repo, [string]$rev, [string]$file) {
    # 1) API di Hugging Face: i metadati del file (lfs.oid e lo SHA-256 del contenuto, anche per i repository
    #    passati allo storage Xet, che non mandano piu l'header X-Linked-Etag). 2) header X-Linked-Etag (vecchi LFS).
    $dir = ''
    $i = $file.LastIndexOf('/')
    if ($i -gt 0) { $dir = $file.Substring(0, $i) }
    foreach ($attempt in 1..3) {
        try {
            $body = @{ paths = @($file); expand = $false } | ConvertTo-Json -Compress
            $r = Invoke-RestMethod -UseBasicParsing -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 60 `
                -Uri "https://huggingface.co/api/models/$repo/paths-info/$rev"
            foreach ($e in @($r)) {
                if ($e.path -eq $file -and $e.PSObject.Properties['lfs'] -and $e.lfs -and $e.lfs.oid -match '^[0-9a-f]{64}$') { return $e.lfs.oid }
            }
        } catch { }
        try {
            $r = Invoke-RestMethod -UseBasicParsing -TimeoutSec 60 -Uri ("https://huggingface.co/api/models/$repo/tree/$rev/" + $dir)
            foreach ($e in @($r)) {
                if ($e.path -eq $file -and $e.PSObject.Properties['lfs'] -and $e.lfs -and $e.lfs.oid -match '^[0-9a-f]{64}$') { return $e.lfs.oid }
            }
        } catch { }
        $url = "https://huggingface.co/$repo/resolve/$rev/$file"
        $headers = & curl.exe -sI --connect-timeout 30 $url
        foreach ($h in $headers) {
            if ($h -match '^(?i)x-linked-etag:\s*"?([0-9a-f]{64})"?') { return $Matches[1] }
        }
        Start-Sleep -Seconds (3 * $attempt)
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
    $env:UV_BREAK_SYSTEM_PACKAGES = '1'   # serve solo per l'interprete portabile (ripiego di New-AppVenv)
    & (Get-Uv) @uvArgs
    if ($LASTEXITCODE -ne 0) { Fail "uv $($uvArgs -join ' ') non riuscito ($LASTEXITCODE)" }
}

# ---------------------------------------------------------------------------------- ambienti Python
# Su alcuni Windows (Smart App Control, regole ASR di Defender, antivirus di terze parti) il python.exe di un venv
# appena creato non si puo avviare ("Accesso negato", os error 5): e un piccolo launcher non firmato diverso dal
# python.exe principale. Ogni ambiente viene quindi provato subito; se Windows lo blocca, l'ambiente diventa una
# copia completa dell'interprete Python (lo stesso python.exe che uv ha gia eseguito con successo), messa nella
# stessa posizione Scripts\python.exe, cosi app, launcher, COLLAUDO e VERIFICA_AMBIENTE non cambiano.
function Test-PythonRuns([string]$py) {
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { for ($i = 1; $i -le 3; $i++) {
        try {
            $out = & $py -c "import sys; print(sys.prefix)" 2>&1
            if ($LASTEXITCODE -eq 0) { return $true }
            $script:LastPythonError = ($out | Out-String).Trim()
        } catch { $script:LastPythonError = $_.Exception.Message }
        Start-Sleep -Seconds (2 * $i)   # l'antivirus a volte blocca il file solo mentre lo analizza
    } } finally { $ErrorActionPreference = $eap }
    return $false
}

function Get-ExecutionBlockDiagnosis {
    $lines = @()
    try {
        $sac = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' -ErrorAction Stop).VerifiedAndReputablePolicyState
        $lines += switch ($sac) { 0 { 'Smart App Control: disattivato' } 1 { 'Smart App Control: ATTIVO (blocca i programmi non firmati)' } 2 { 'Smart App Control: in valutazione' } default { "Smart App Control: stato $sac" } }
    } catch { $lines += 'Smart App Control: stato non leggibile' }
    try {
        $mp = Get-MpPreference -ErrorAction Stop
        $asr = @($mp.AttackSurfaceReductionRules_Ids)
        if ($asr -contains '01443614-cd74-433a-b99e-2ecdc07bfc25') { $lines += 'Defender: regola ASR "blocca eseguibili poco diffusi" presente' }
        if ($mp.EnableControlledFolderAccess -eq 1) { $lines += 'Defender: accesso controllato alle cartelle ATTIVO' }
    } catch { }
    try {
        $ev = Get-WinEvent -FilterHashtable @{ LogName = 'Microsoft-Windows-CodeIntegrity/Operational'; Id = 3077, 3033, 3034; StartTime = (Get-Date).AddMinutes(-15) } -MaxEvents 3 -ErrorAction Stop
        foreach ($e in $ev) { $lines += ("Code Integrity {0}: {1}" -f $e.Id, (($e.Message -split "`n")[0]).Trim()) }
    } catch { }
    try {
        $th = Get-MpThreatDetection -ErrorAction Stop | Where-Object { $_.InitialDetectionTime -gt (Get-Date).AddMinutes(-30) } | Select-Object -First 3
        foreach ($t in $th) { $lines += ("Defender ha bloccato: {0}" -f (($t.Resources | Select-Object -First 1))) }
    } catch { }
    return $lines
}

# Regola ASR di Defender "Blocca l'esecuzione di file eseguibili a meno che non soddisfino criteri di prevalenza,
# eta o elenco attendibile": blocca StudioLauncher.exe, LACS.exe e il Python dell'app ("Azione rischiosa bloccata").
$script:RocmIndexUsed = $null
$script:AsrPrevalenceRule = '01443614-cd74-433a-b99e-2ecdc07bfc25'

function Get-StudioAsrFolders { return @($script:AppRoot, $script:LacsHome) }

function Test-AsrBlocksStudio {
    try { $mp = Get-MpPreference -ErrorAction Stop } catch { return $false }
    $ids = @($mp.AttackSurfaceReductionRules_Ids)
    $acts = @($mp.AttackSurfaceReductionRules_Actions)
    $i = [array]::IndexOf($ids, $script:AsrPrevalenceRule)
    if ($i -lt 0 -or $i -ge $acts.Count) { return $false }
    if ([int]$acts[$i] -notin @(1, 6)) { return $false }   # 1 = blocca, 6 = avvisa; 0/2 = disattivata/controllo
    $ex = @($mp.AttackSurfaceReductionOnlyExclusions | Where-Object { $_ -and $_ -notmatch '^N/A' })
    if ($ex.Count -eq 0 -and ($mp.AttackSurfaceReductionOnlyExclusions -match '^N/A')) { return $true }   # non leggibili senza admin
    foreach ($f in Get-StudioAsrFolders) {
        $covered = $false
        foreach ($e in $ex) { if ($f.TrimEnd('\').StartsWith($e.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)) { $covered = $true } }
        if (-not $covered) { return $true }
    }
    return $false
}

function Show-AsrAdvice {
    Write-Warn2 'Defender ha attiva la regola che blocca i programmi nuovi e poco diffusi ("Azione rischiosa bloccata"):'
    Write-Warn2 'StudioLauncher.exe, LACS.exe e il Python dello Studio non potrebbero partire.'
    Write-Info 'Soluzione (solo le cartelle dello Studio, l''antivirus continua a controllarle): rilancia con'
    Write-Info '   INSTALLA.bat -EsclusioneDefender      (chiede la conferma di amministratore)'
    Write-Info 'oppure in PowerShell come amministratore:'
    foreach ($f in Get-StudioAsrFolders) { Write-Info ('   Add-MpPreference -AttackSurfaceReductionOnlyExclusions "{0}"' -f $f) }
}

function Add-StudioAsrExclusion {
    $cmds = (Get-StudioAsrFolders | ForEach-Object { "Add-MpPreference -AttackSurfaceReductionOnlyExclusions '{0}'" -f ($_ -replace "'", "''") }) -join '; '
    Write-Info 'Aggiungo l''esclusione dalla regola ASR per le cartelle dello Studio (conferma di amministratore)...'
    try {
        $p = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList @('-NoProfile', '-Command', $cmds)
        if ($p.ExitCode -eq 0) { Write-Ok 'Esclusione aggiunta: Defender non blocca piu i programmi dello Studio' }
        else { Write-Warn2 "Esclusione non aggiunta (codice $($p.ExitCode))" }
    } catch { Write-Warn2 "Esclusione non aggiunta: $($_.Exception.Message)" }
}

function Get-UvBasePython([string]$version) {
    $env:UV_PYTHON_INSTALL_DIR = Join-Path (Get-DataPath 'tools') 'python'
    $uv = Get-Uv
    $p = $null
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        $p = (& $uv python find $version --managed-python 2>$null | Select-Object -First 1)
        if (-not $p) { $p = (& $uv python find $version 2>$null | Select-Object -First 1) }
    } catch { } finally { $ErrorActionPreference = $eap }
    if (-not $p -or -not (Test-Path $p)) { Fail "Python $version di uv non trovato: riesegui INSTALLA.bat" }
    return $p.Trim()
}

function New-PortablePython([string]$venv, [string]$version) {
    $base = Get-UvBasePython $version
    $baseDir = Split-Path $base -Parent
    if (Test-Path $venv) { Remove-Item -Recurse -Force $venv }
    $scripts = Join-Path $venv 'Scripts'
    New-Item -ItemType Directory -Force -Path $scripts | Out-Null
    Write-Info "Copio l'interprete Python ($baseDir) in $scripts"
    Copy-Item -Path (Join-Path $baseDir '*') -Destination $scripts -Recurse -Force
    Get-ChildItem -Path $scripts -Recurse -Filter 'EXTERNALLY-MANAGED' -ErrorAction SilentlyContinue | Remove-Item -Force
    Set-Content -Path (Join-Path $venv 'LACS_PORTABLE.txt') -Value "Interprete portabile creato da INSTALLA perche Windows blocca il python.exe dei venv.`r`nBase: $base" -Encoding UTF8
    return (Join-Path $scripts 'python.exe')
}

function New-AppVenv([string]$name, [string]$version) {
    $venv = Join-Path (Get-DataPath 'tools') "venvs\$name"
    $py = Join-Path $venv 'Scripts\python.exe'
    if ((Test-Path $py) -and (Test-PythonRuns $py)) { return $venv }
    if (-not (Test-Path $py)) {
        Invoke-Uv @('venv', $venv, '--python', $version, '--seed') | Out-Host
        if (Test-PythonRuns $py) { return $venv }
    }
    Write-Warn2 "Windows non permette di avviare $py"
    if ($script:LastPythonError) { Write-Info "Dettaglio: $($script:LastPythonError)" }
    foreach ($l in (Get-ExecutionBlockDiagnosis)) { Write-Info $l }
    Write-Info 'Ripiego: uso una copia completa dell''interprete Python, che Windows ha gia lasciato avviare.'
    $py = New-PortablePython $venv $version
    if (-not (Test-PythonRuns $py)) {
        Fail ("Windows blocca anche l'interprete Python ($py). Apri Sicurezza di Windows > Protezione da virus e minacce > Cronologia protezione, " +
              "consenti il file bloccato e riesegui INSTALLA.bat. Dettaglio: $($script:LastPythonError)")
    }
    Write-Ok 'Interprete Python portabile pronto'
    return $venv
}

function Get-VenvPython([string]$name) { return (Join-Path (Get-DataPath 'tools') "venvs\$name\Scripts\python.exe") }

function Invoke-AppPython([string[]]$pyArgs) {
    $py = Get-VenvPython 'app'
    if (-not (Test-Path $py)) { Fail 'Ambiente Python dell''app non installato' }
    Push-Location $script:AppRoot
    try {
        # l'output passa da Write-Host cosi finisce anche in install.log (il transcript non registra i programmi esterni)
        $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        try { & $py @pyArgs 2>&1 | ForEach-Object { Write-Host "    $_" } } finally { $ErrorActionPreference = $eap }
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
    $venv = New-AppVenv $spec.name '3.12'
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
    return ((& $py -c "import importlib.metadata as m;print(m.version('torch'))") | Select-Object -Last 1).Trim()
}

function Get-InstalledPins([string]$py, [string[]]$names) {
    # "nome==versione" dai metadati dei pacchetti installati (cio che il resolver di uv vede), solo quelli presenti
    $code = "import importlib.metadata as m`nfor n in '" + ($names -join ' ') + "'.split():`n    try: print(n + '==' + m.version(n))`n    except m.PackageNotFoundError: pass"
    $out = & $py -c $code
    if ($LASTEXITCODE -ne 0) { Fail "Lettura delle versioni installate non riuscita ($py)" }
    return @($out | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^[A-Za-z0-9_.-]+==\S+$' })
}

function Install-Pip([string]$id, $spec, $gpu) {
    $py = Get-VenvPython $spec.venv
    $constraint = @()
    if ($spec.PSObject.Properties['create_venv']) {
        # ambiente dedicato (es. 'tts'): dipendenze incompatibili con ComfyUI restano separate
        $venv = New-AppVenv $spec.venv $spec.create_venv.python
        if ($spec.create_venv.torch -eq 'auto') {
            $tv = Install-TorchFor $py $gpu
            $cfile = Join-Path (Get-DataPath 'cache') "torch-constraints-$($spec.venv).txt"
            Set-Content -Path $cfile -Value @(Get-InstalledPins $py @('torch', 'torchaudio')) -Encoding ASCII
            $constraint = @('--constraint', $cfile)
        }
    }
    if (-not (Test-Path $py)) { Fail "Ambiente '$($spec.venv)' mancante per $($spec.label)" }
    if ($spec.PSObject.Properties['lock']) {
        Invoke-Uv @('pip', 'install', '--python', $py, '--require-hashes', '-r', (Join-Path $script:AppRoot $spec.lock))
        $ver = $spec.lock
    } else {
        if (-not $constraint) {
            # ambiente gia esistente (es. ComfyUI con torch-directml): il pacchetto non deve cambiare PyTorch
            $pins = @(Get-InstalledPins $py @('torch', 'torchvision', 'torchaudio'))
            if ($pins.Count -gt 0) {
                $cfile = Join-Path (Get-DataPath 'cache') "torch-constraints-$($spec.venv)-$id.txt"
                Set-Content -Path $cfile -Value $pins -Encoding ASCII
                $constraint = @('--constraint', $cfile)
                $ti = $script:RocmIndexUsed
                $ce = Get-LockEntry 'comfyui'
                if (-not $ti -and $ce) { try { $ti = $ce.torch_index } catch { $ti = $null } }
                if ($spec.venv -eq 'comfyui' -and $ti) {
                    $constraint += @('--extra-index-url', $ti, '--index-strategy', 'unsafe-best-match')
                }
            }
        }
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

# ---------------------------------------------------------------------------------- PyTorch per GPU AMD (ROCm)
# Indici dei pacchetti PyTorch ROCm per Windows di AMD (progetto TheRock): prima lo stabile, poi il nightly.
$script:RocmIndexes = @('https://stable.repo.amd.com/rocm/whl-next/', 'https://nightly.repo.amd.com/rocm/whl-next/')

function Get-AmdGfxTarget([string]$name) {
    # architettura della GPU (gfx) dal nome commerciale; $null se sconosciuta
    $map = [ordered]@{
        'RX 9070' = 'gfx1201'; 'RX 9060' = 'gfx1200'; 'R9700' = 'gfx1201'
        'RX 7900' = 'gfx1100'; 'RX 7800' = 'gfx1101'; 'RX 7700' = 'gfx1101'; 'RX 7600' = 'gfx1102'
        'RX 6950' = 'gfx1030'; 'RX 6900' = 'gfx1030'; 'RX 6800' = 'gfx1030'
        'RX 6750' = 'gfx1031'; 'RX 6700' = 'gfx1031'
        'RX 6650' = 'gfx1032'; 'RX 6600' = 'gfx1032'; 'W6600' = 'gfx1032'
        'RX 6500' = 'gfx1034'; 'RX 6400' = 'gfx1034'
    }
    foreach ($k in $map.Keys) { if ($name -match [regex]::Escape($k)) { return $map[$k] } }
    return $null
}

function Test-PipPackage([string]$py, [string]$name) {
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    # nessun traceback sullo stderr (in PowerShell 5.1 finirebbe nel log come errore rosso anche se e solo un "no")
    try { & $py -c "import importlib.metadata as m, sys`ntry: m.version('$name')`nexcept Exception: sys.exit(1)" 2>$null | Out-Null; return ($LASTEXITCODE -eq 0) }
    finally { $ErrorActionPreference = $eap }
}

function Test-TorchGpu([string]$py) {
    # la GPU deve rispondere davvero: calcolo di prova sul dispositivo (ROCm si presenta come "cuda" in PyTorch)
    $code = "import torch`nassert torch.cuda.is_available(), 'GPU non vista da PyTorch'`nx = torch.ones(256, 256, device='cuda')`nprint(torch.__version__, torch.cuda.get_device_name(0), float((x @ x).sum()))"
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        $out = & $py -c $code 2>&1
        $txt = ($out | Out-String).Trim()
        if ($LASTEXITCODE -eq 0) { Write-Ok "PyTorch vede la GPU: $txt"; return $true }
        Write-Warn2 ("Prova della GPU non riuscita: " + (($txt -split "`n") | Select-Object -Last 1))
        return $false
    } finally { $ErrorActionPreference = $eap }
}

# 1.45: PyTorch per ComfyUI fermo alla serie 2.15. Con torch 2.16 (uscito a dicembre) ComfyUI 0.47 non carica i nodi
# latent, post_processing e morphology ("torch.jit has no attribute script"); e senza limite uv sceglieva torch 2.16
# da PyPI, senza ROCm, al posto di 2.15.0+rocm10.2.0 di AMD (PC di Stefano, 27 dicembre).
$script:TorchMax = @{ torch = '<2.16'; torchvision = '<0.30'; torchaudio = '<2.12' }

function Install-RocmTorch([string]$py, [string]$gfx) {
    foreach ($idx in $script:RocmIndexes) {
        $pre = @(); if ($idx -match 'nightly') { $pre = @('--prerelease', 'allow') }
        Write-Info "PyTorch ROCm ($gfx) da $idx"
        $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        # torch gia ROCm: niente reinstallazione (scaricherebbe di nuovo diversi GB); torch CPU o assente: si sostituisce
        $tv = (& $py -c "import importlib.metadata as m`ntry: print(m.version('torch'))`nexcept Exception: print('')" 2>$null | Select-Object -Last 1)
        $re = @(); if ("$tv" -notmatch '\+rocm') { $re = @('--reinstall-package', 'torch', '--reinstall-package', 'torchvision') }
        try {
            # 1.45: --reinstall-package. Dopo una riparazione "CPU" restava torch 2.15.0+cpu: per uv soddisfaceva gia
            # "torch[device-gfx1032]" e non installava nulla ("Checked 2 packages"), cosi la prova della GPU girava su un
            # PyTorch senza ROCm e falliva (PC di Stefano, 16 dicembre).
            & (Get-Uv) pip install --python $py --index-url $idx --index-strategy unsafe-best-match --extra-index-url https://pypi.org/simple @pre @re "torch[device-$gfx]$($script:TorchMax.torch)" "torchvision[device-$gfx]$($script:TorchMax.torchvision)" 2>&1 | ForEach-Object { Write-Host "    $_" }
            $rc = $LASTEXITCODE
        } finally { $ErrorActionPreference = $eap }
        if ($rc -ne 0) { Write-Warn2 "PyTorch ROCm non disponibile da $idx"; continue }
        # torchaudio CPU rimasto da una riparazione precedente blocca l'import di torch ROCm: si toglie, si rimette dopo
        $eap2 = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        if ((& $py -c "import importlib.metadata as m`ntry: print(m.version('torchaudio'))`nexcept Exception: print('')" 2>$null) -match '\+cpu') {
            & (Get-Uv) pip uninstall --python $py torchaudio 2>&1 | ForEach-Object { Write-Host "    $_" }
        }
        $ErrorActionPreference = $eap2
        if (Test-TorchGpu $py) {
            $script:RocmIndexUsed = $idx
            # torchaudio e facoltativo per ComfyUI: se manca per questa piattaforma si prosegue
            $ErrorActionPreference = 'Continue'
            & (Get-Uv) pip install --python $py --index-url $idx --index-strategy unsafe-best-match --extra-index-url https://pypi.org/simple @pre "torchaudio$($script:TorchMax.torchaudio)" 2>&1 | ForEach-Object { Write-Host "    $_" }
            if ($LASTEXITCODE -ne 0) { Write-Warn2 'torchaudio ROCm non disponibile: non serve per immagini e video' }
            $ErrorActionPreference = $eap
            return $true
        }
    }
    return $false
}

# PyTorch per ComfyUI secondo la GPU. Restituisce backend ('cuda', 'rocm', 'cpu'), argomenti di avvio e indici extra.
# torch-directml esiste solo per PyTorch 2.4.1, con cui ComfyUI 0.47 non si avvia (comfy_kitchen) e che non accetta
# piu --directml: sulle AMD si usa PyTorch ROCm per Windows (AMD TheRock); se la GPU non risponde, la CPU.
function Install-ComfyTorch([string]$py, $gpu) {
    if (Test-PipPackage $py 'torch-directml') {
        Write-Info 'Rimozione di torch-directml (non compatibile con ComfyUI 0.47)'
        $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        try { & (Get-Uv) pip uninstall --python $py torch-directml torch torchvision torchaudio 2>&1 | ForEach-Object { Write-Host "    $_" } }
        finally { $ErrorActionPreference = $eap }
    }
    switch ($gpu.backend) {
        'cuda' {
            Write-Info "PyTorch per NVIDIA ($($gpu.name)): indice cu128 (supporta anche le RTX serie 50)"
            Invoke-Uv @('pip', 'install', '--python', $py, "torch$($script:TorchMax.torch)", "torchvision$($script:TorchMax.torchvision)", "torchaudio$($script:TorchMax.torchaudio)", '--index-url', 'https://download.pytorch.org/whl/cu128')
            return @{ backend = 'cuda'; launch = @(); extra = @() }
        }
        'directml' {
            $gfx = Get-AmdGfxTarget $gpu.name
            if ($gfx) {
                Write-Info "GPU AMD $($gpu.name) ($gfx): PyTorch ROCm per Windows (AMD TheRock)"
                $ok = $false
                try { $ok = Install-RocmTorch $py $gfx } catch { Write-Warn2 "PyTorch ROCm non installato: $($_.Exception.Message)" }
                if ($ok) {
                    $launch = @()
                    # RDNA2 (RX 6000): ComfyUI sceglierebbe bf16, circa 2 volte piu lento dell'fp16 su queste schede
                    if ($gfx -like 'gfx103*') { $launch += '--force-fp16' }
                    # 1.45: sulla RX 6600 (gfx1032) i passi del disegno riuscivano (1 min 30 s per 30 passi) e il blocco
                    # hipErrorLaunchFailure arrivava sempre alla decodifica VAE: la decodifica si fa sulla CPU (pochi secondi)
                    if ($gfx -like 'gfx103*') { $launch += '--cpu-vae' }
                    return @{ backend = 'rocm'; launch = $launch; extra = @('--extra-index-url', $script:RocmIndexUsed, '--index-strategy', 'unsafe-best-match') }
                }
            } else { Write-Warn2 "GPU $($gpu.name): nessun PyTorch GPU per Windows compatibile con ComfyUI" }
        }
    }
    return (Install-CpuTorch $py)
}

function Install-CpuTorch([string]$py) {
    Write-Warn2 'ComfyUI usera la CPU: funziona, ma immagini, video e musica saranno molto lenti.'
    # 1.45: i pacchetti ROCm di una prova GPU non riuscita (diversi GB) restavano nell'ambiente: si tolgono
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $left = @(& $py -c "import importlib.metadata as m`nprint(' '.join(sorted({d.metadata['Name'] for d in m.distributions() if (d.metadata['Name'] or '').lower().startswith(('rocm', 'amd-torch', 'amd_torch'))})))" 2>$null | Select-Object -Last 1)
    if ("$left".Trim()) { & (Get-Uv) pip uninstall --python $py @("$left".Trim() -split ' ') 2>&1 | ForEach-Object { Write-Host "    $_" } }
    $ErrorActionPreference = $eap
    Invoke-Uv @('pip', 'install', '--python', $py, '--reinstall', "torch$($script:TorchMax.torch)", "torchvision$($script:TorchMax.torchvision)", "torchaudio$($script:TorchMax.torchaudio)", '--index-url', 'https://download.pytorch.org/whl/cpu')
    return @{ backend = 'cpu'; launch = @('--cpu'); extra = @() }
}

function Install-ComfyRequirements([string]$py, [string]$req, [string[]]$extraIdx) {
    # Versioni dei pacchetti installati (metadati della distribuzione, non torch.__version__: su Windows le ruote
    # di PyPI dichiarano "2.4.1" ma torch.__version__ dice "2.4.1+cpu", vincolo che nessun indice soddisfa).
    $pins = @(Get-InstalledPins $py @('torch', 'torchvision', 'torchaudio'))
    if (-not ($pins | Where-Object { $_ -like 'torch==*' })) { Fail 'PyTorch non risulta installato nell''ambiente di ComfyUI' }
    $constraints = Join-Path (Get-DataPath 'cache') 'torch-constraints.txt'
    Set-Content -Path $constraints -Value $pins -Encoding ASCII
    Write-Info ("Vincoli PyTorch per ComfyUI: " + ($pins -join ', '))
    Invoke-Uv (@('pip', 'install', '--python', $py, '-r', $req, '--constraint', $constraints) + $extraIdx)
}

# Prova di avvio vera: ComfyUI carica PyTorch, i nodi e il server con gli stessi argomenti del launcher, poi esce
# (--quick-test-for-ci). Cosi un'installazione che non parte non viene mai registrata come buona.
function Test-ComfyStarts([string]$py, [string]$dest, [string[]]$launch) {
    Write-Info ("Prova di avvio di ComfyUI (" + ((@($launch) + '--quick-test-for-ci') -join ' ') + ")")
    $out = Join-Path (Get-DataPath 'cache') 'comfyui_output'
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        Push-Location $dest
        $txt = & $py (Join-Path $dest 'main.py') --listen 127.0.0.1 --port 8189 --disable-auto-launch @launch --output-directory $out --quick-test-for-ci 2>&1 | Out-String
        $rc = $LASTEXITCODE
    } finally { Pop-Location; $ErrorActionPreference = $eap }
    if ($rc -eq 0) { Write-Ok 'ComfyUI si avvia correttamente'; return $true }
    Write-Warn2 "ComfyUI non si avvia (codice $rc). Ultime righe:"
    ($txt -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 12) | ForEach-Object { Write-Host "    $_" }
    return $false
}

# ComfyUI installato da una versione precedente con DirectML (non piu supportato): va rifatto il suo ambiente.
function Test-ComfyStale {
    $e = Get-LockEntry 'comfyui'
    if (-not $e -or -not $e.PSObject.Properties['python']) { return $false }
    if ($e.PSObject.Properties['backend'] -and $e.backend -eq 'directml') { return $true }
    if ($e.PSObject.Properties['launch_args'] -and (@($e.launch_args) -contains '--directml')) { return $true }
    return -not (Test-Path $e.python)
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
        $venv = New-AppVenv $spec.venv '3.12'
        $py = Join-Path $venv 'Scripts\python.exe'
        $req = Join-Path $dest $spec.requirements_in_archive
        $t = Install-ComfyTorch $py $gpu
        $ready = $false
        try {
            Install-ComfyRequirements $py $req $t.extra
            $ready = Test-ComfyStarts $py $dest $t.launch
        } catch { Write-Warn2 "Dipendenze di ComfyUI non installate con PyTorch $($t.backend): $($_.Exception.Message)" }
        if (-not $ready -and $t.backend -ne 'cpu') {
            Write-Warn2 "ComfyUI non parte con PyTorch $($t.backend): ripiego sulla CPU (funziona, ma lento)."
            $t = Install-CpuTorch $py
            Install-ComfyRequirements $py $req @()
            $ready = Test-ComfyStarts $py $dest $t.launch
        }
        if (-not $ready) { Fail "ComfyUI non si avvia nemmeno sulla CPU: vedi le righe qui sopra e $(Join-Path (Get-DataPath 'logs') 'install.log')" }
        $tv = ((Get-InstalledPins $py @('torch')) | Select-Object -First 1) -replace '^torch==', ''
        Invoke-AppPython @('-m', 'backend.app.cli', 'comfy-paths', $dest)
        if ($t.backend -eq 'rocm') { $entry['torch_index'] = $script:RocmIndexUsed }
        $entry['python'] = $py; $entry['venv'] = $venv; $entry['torch'] = $tv; $entry['backend'] = $t.backend
        $entry['launch_args'] = @('--listen', '127.0.0.1', '--port', '8188', '--disable-auto-launch') + $t.launch
        $entry['exe'] = (Join-Path $dest 'main.py')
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
        $sha = $null
        if ($f -eq $spec.file -and $spec.PSObject.Properties['sha256'] -and $spec.sha256) { $sha = $spec.sha256 }   # impronta fissata nel manifest
        if (-not $sha) { $sha = Get-HfSha256 $spec.repo $spec.rev $f }
        if (-not $sha -and $f.EndsWith('.safetensors')) {
            Fail ("Hugging Face non ha restituito lo SHA-256 di ${f} (ne dall'API ne dagli header): download annullato per sicurezza. " +
                  "Controlla la connessione a huggingface.co e riesegui INSTALLA.bat: riprende da qui.")
        }
        $got = Invoke-Download ("https://huggingface.co/{0}/resolve/{1}/{2}" -f $spec.repo, $spec.rev, $f) $dest $sha
        $recorded += @{ path = $dest; sha256 = $got }
    }
    Set-LockEntry $id @{ version = "$($spec.repo)@$($spec.rev)"; path = $recorded[0].path; sha256 = $recorded[0].sha256; files = $recorded; license = $spec.license }
    Write-Ok "$($spec.label) installato"
}

# Cartella dei modelli Ollama. Se sul PC c'e gia un archivio Ollama (variabile OLLAMA_MODELS o
# %USERPROFILE%\.ollama\models) lo Studio usa quello: stessi modelli, niente doppioni da scaricare.
function Get-OllamaModelsDir {
    $s = Get-Settings
    if ($s -and $s.PSObject.Properties['services'] -and $s.services.PSObject.Properties['ollama_models_dir'] -and $s.services.ollama_models_dir -and (Test-Path $s.services.ollama_models_dir)) {
        return $s.services.ollama_models_dir
    }
    $candidates = @(
        [Environment]::GetEnvironmentVariable('OLLAMA_MODELS', 'User'),
        [Environment]::GetEnvironmentVariable('OLLAMA_MODELS', 'Machine'),
        (Join-Path $env:USERPROFILE '.ollama\models')
    ) | Where-Object { $_ }
    foreach ($c in $candidates) {
        if (Test-Path (Join-Path $c 'manifests')) {
            Save-SettingsPatch @{ services = @{ ollama_models_dir = $c } }
            return $c
        }
    }
    return (Join-Path (Get-DataPath 'models') 'ollama')
}

function Get-OllamaInstalledModels {
    try {
        $r = Invoke-RestMethod -UseBasicParsing -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 10
        return @($r.models | ForEach-Object { $_.name })
    } catch { return @() }
}

function Start-OllamaIfNeeded {
    try { $null = Invoke-RestMethod -UseBasicParsing -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 2; Write-Info 'Ollama gia avviato sul PC: uso quello e i suoi modelli'; return $null } catch { }
    $e = Get-LockEntry 'ollama'
    if (-not $e) { Fail 'Ollama non installato' }
    $env:OLLAMA_MODELS = Get-OllamaModelsDir
    Write-Info "Cartella modelli Ollama: $($env:OLLAMA_MODELS)"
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
    $e = Get-LockEntry 'ollama'
    $have = Get-OllamaInstalledModels
    $names = @($model, "$($model):latest")
    if ($model -notmatch ':') { $names += "$($model):latest" }
    if (@($have | Where-Object { $names -contains $_ }).Count -gt 0) {
        Set-LockEntry $id @{ version = $model; model = $model; license = $spec.license }
        Write-Ok "Modello $model gia presente in Ollama: non scarico nulla"
        return
    }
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
