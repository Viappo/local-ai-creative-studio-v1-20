# Verifica della firma delle release (sez. 42): manifest SHA-256 di ogni file + firma RSA (PKCS#1 v1.5, SHA-256).
# La stessa logica di tools/release_sign.py. Caricato da common.ps1; senza effetti collaterali.

$script:ReleaseSkipDirs = @('.git', '__pycache__', '.pytest_cache', 'target', 'gen', 'node_modules', '.github')
$script:ReleaseSkipSuffix = @('.pyc', '.pyo')
$script:ReleaseSkipNames = @('thumbs.db', 'ehthumbs.db', 'desktop.ini', '.ds_store')

function Get-ReleaseFiles {
    param([Parameter(Mandatory)][string]$Root)
    $base = (Resolve-Path $Root).Path.TrimEnd('\', '/')
    $out = New-Object System.Collections.Generic.List[string]
    foreach ($f in Get-ChildItem -LiteralPath $base -Recurse -File -Force) {
        $rel = $f.FullName.Substring($base.Length + 1).Replace('\', '/')
        $parts = $rel.Split('/')
        $skip = $false
        for ($i = 0; $i -lt $parts.Length - 1; $i++) { if ($script:ReleaseSkipDirs -contains $parts[$i]) { $skip = $true; break } }
        if ($skip) { continue }
        if ($script:ReleaseSkipSuffix -contains $f.Extension.ToLower()) { continue }
        if ($script:ReleaseSkipNames -contains $f.Name.ToLower()) { continue }
        if ($rel -eq 'RELEASE_MANIFEST.json' -or $rel -eq 'RELEASE_MANIFEST.sig') { continue }
        $out.Add($rel)
    }
    return , $out
}

function Get-ReleaseKeyFingerprint {
    param([Parameter(Mandatory)][string]$KeyFile)
    $k = Get-Content -LiteralPath $KeyFile -Raw | ConvertFrom-Json
    return $k.fingerprint
}

function Test-ReleaseSignature {
    param([Parameter(Mandatory)][string]$Root, [Parameter(Mandatory)][string]$KeyFile)
    $mf = Join-Path $Root 'RELEASE_MANIFEST.json'
    $sf = Join-Path $Root 'RELEASE_MANIFEST.sig'
    $res = [pscustomobject]@{ Ok = $false; Signed = $false; Reason = $null; Version = $null; Files = 0; Problems = @() }
    if (-not (Test-Path -LiteralPath $mf) -or -not (Test-Path -LiteralPath $sf)) { $res.Reason = 'release non firmata'; return $res }
    $res.Signed = $true
    $key = Get-Content -LiteralPath $KeyFile -Raw | ConvertFrom-Json
    $p = New-Object System.Security.Cryptography.RSAParameters
    $p.Modulus = [Convert]::FromBase64String($key.modulus)
    $p.Exponent = [Convert]::FromBase64String($key.exponent)
    $rsa = [System.Security.Cryptography.RSA]::Create()
    $rsa.ImportParameters($p)
    $data = [IO.File]::ReadAllBytes($mf)
    $sig = [Convert]::FromBase64String((Get-Content -LiteralPath $sf -Raw).Trim())
    $valid = $false
    try {
        $valid = $rsa.VerifyData($data, $sig, [System.Security.Cryptography.HashAlgorithmName]::SHA256, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
    } catch { $valid = $false }
    if (-not $valid) { $res.Reason = 'firma non valida'; return $res }
    $m = [Text.Encoding]::UTF8.GetString($data) | ConvertFrom-Json
    $res.Version = $m.version
    $problems = New-Object System.Collections.Generic.List[string]
    $expected = @{}
    foreach ($prop in $m.files.PSObject.Properties) {
        $expected[$prop.Name] = $true
        $f = Join-Path $Root ($prop.Name.Replace('/', [IO.Path]::DirectorySeparatorChar))
        if (-not (Test-Path -LiteralPath $f -PathType Leaf)) { $problems.Add("manca $($prop.Name)"); continue }
        $h = (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLower()
        if ($h -ne $prop.Value) { $problems.Add("modificato $($prop.Name)") }
    }
    foreach ($rel in (Get-ReleaseFiles -Root $Root)) {
        if (-not $expected.ContainsKey($rel)) { $problems.Add("file non previsto $rel") }
    }
    $res.Files = $expected.Count
    $res.Problems = @($problems)
    $res.Ok = ($problems.Count -eq 0)
    if (-not $res.Ok) { $res.Reason = (@($problems) | Select-Object -First 5) -join '; ' }
    return $res
}
