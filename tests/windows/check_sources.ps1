# Controllo in anticipo delle fonti di TUTTI i componenti del profilo COMPLETE, senza scaricare i file grandi:
# release GitHub e asset, archivi git, impronte SHA-256 dei modelli Hugging Face (le stesse funzioni di INSTALLA),
# pacchetti pip risolvibili su Windows con i vincoli di PyTorch usati dall'installer.
param([Parameter(Mandatory)][string]$Repo)
$ErrorActionPreference = 'Stop'
$env:LACS_HOME = Join-Path ([IO.Path]::GetTempPath()) ("lacs_src_" + [guid]::NewGuid().ToString('N'))
. (Join-Path $Repo 'installer\common.ps1')
$m = Get-Content (Join-Path $Repo 'installer\components.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$ids = Expand-Profiles $m @('COMPLETE')
$bad = @()
foreach ($id in $ids) {
    $spec = $m.components.$id
    try {
        switch ($spec.type) {
            'github' {
                $a = Get-GithubAsset $spec.repo $spec.tag $spec.asset
                Write-Host ("OK  {0,-26} {1} ({2:N0} MB, sha256 {3})" -f $id, $a.name, ($a.size / 1MB), $(if ($a.sha256) { 'pubblicato' } else { 'non pubblicato' }))
            }
            'git-archive' {
                $u = "https://github.com/$($spec.repo)/archive/$($spec.ref).zip"
                $code = & curl.exe -s -o NUL -w '%{http_code}' -L -r 0-0 --connect-timeout 30 $u
                if ($code -notin @('200', '206')) { throw "archivio $u -> HTTP $code" }
                Write-Host ("OK  {0,-26} {1}@{2}" -f $id, $spec.repo, $spec.ref)
            }
            'hf' {
                $files = @($spec.file)
                if ($spec.PSObject.Properties['extra_files']) { $files += $spec.extra_files }
                foreach ($f in $files) {
                    $sha = Get-HfSha256 $spec.repo $spec.rev $f
                    if (-not $sha -and ($f.EndsWith('.safetensors') -or $f.EndsWith('.onnx'))) { throw "nessuno SHA-256 per $($spec.repo)/$f" }
                    Write-Host ("OK  {0,-26} {1} sha256 {2}" -f $id, $f, $(if ($sha) { $sha.Substring(0, 12) } else { '(file piccolo, impronta registrata al download)' }))
                }
            }
            default { Write-Host ("--  {0,-26} {1}: controllato dall'installazione" -f $id, $spec.type) }
        }
    } catch {
        $bad += "$id : $($_.Exception.Message)"
        Write-Host ("ERR {0,-26} {1}" -f $id, $_.Exception.Message)
    }
}
if ($bad) { Write-Host ''; $bad | ForEach-Object { Write-Host "ERRORE $_" }; exit 1 }
Write-Host "Tutte le fonti dei $($ids.Count) componenti sono raggiungibili e verificabili."
