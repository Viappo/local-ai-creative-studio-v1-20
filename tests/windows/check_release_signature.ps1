# Prova su Windows della verifica delle release (Windows PowerShell 5.1 e PowerShell 7): le firme prodotte da
# tools/release_sign.py devono essere riconosciute da installer/release_signature.ps1, e ogni alterazione respinta.
param([Parameter(Mandatory)][string]$Repo)
$ErrorActionPreference = 'Stop'
. (Join-Path $Repo 'installer\release_signature.ps1')
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("lacs_sig_" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$key = Join-Path $tmp 'priv.json'; $pub = Join-Path $tmp 'pub.json'
python (Join-Path $Repo 'tools\release_sign.py') keygen $key $pub | Out-Null
if ($LASTEXITCODE) { throw 'keygen' }

# 1) l'intero albero del progetto (stesse regole di esclusione in Python e PowerShell)
$rel = Join-Path $tmp 'release'
robocopy $Repo $rel /E /XD .git __pycache__ .pytest_cache target /NFL /NDL /NJH /NJS /NP | Out-Null
python (Join-Path $Repo 'tools\release_sign.py') sign $rel $key | Out-Null
if ($LASTEXITCODE) { throw 'sign' }
$r = Test-ReleaseSignature -Root $rel -KeyFile $pub
if (-not $r.Ok) { throw "release firmata non riconosciuta: $($r.Reason)" }
Write-Host "OK: $($r.Files) file verificati, versione $($r.Version)"
# file creati da Esplora risorse (miniature, impostazioni della cartella): non contano
Set-Content -LiteralPath (Join-Path $rel 'desktop\app\icons\Thumbs.db') -Value 'x'
Set-Content -LiteralPath (Join-Path $rel 'desktop.ini') -Value '[.ShellClassInfo]'
$r = Test-ReleaseSignature -Root $rel -KeyFile $pub
if (-not $r.Ok) { throw "Thumbs.db o desktop.ini respinti: $($r.Reason)" }

# 2) file alterato, file aggiunto, chiave diversa, release senza firma
$f = Join-Path $rel 'backend\app\main.py'
Add-Content -LiteralPath $f -Value '# alterato'
$r = Test-ReleaseSignature -Root $rel -KeyFile $pub
if ($r.Ok -or $r.Reason -notmatch 'modificato backend/app/main.py') { throw "alterazione non rilevata: $($r.Reason)" }
python (Join-Path $Repo 'tools\release_sign.py') sign $rel $key | Out-Null
Set-Content -LiteralPath (Join-Path $rel 'backend\app\aggiunto.py') -Value 'import os'
$r = Test-ReleaseSignature -Root $rel -KeyFile $pub
if ($r.Ok -or $r.Reason -notmatch 'file non previsto backend/app/aggiunto.py') { throw "file aggiunto non rilevato: $($r.Reason)" }
Remove-Item -LiteralPath (Join-Path $rel 'backend\app\aggiunto.py')
$r = Test-ReleaseSignature -Root $rel -KeyFile (Join-Path $Repo 'installer\release_key.json')
if ($r.Ok -or $r.Reason -ne 'firma non valida') { throw "chiave diversa accettata: $($r.Reason)" }
Remove-Item -LiteralPath (Join-Path $rel 'RELEASE_MANIFEST.sig')
$r = Test-ReleaseSignature -Root $rel -KeyFile $pub
if ($r.Signed -or $r.Reason -ne 'release non firmata') { throw 'release senza firma non riconosciuta' }
Remove-Item -Recurse -Force -LiteralPath $tmp
Write-Host "Verifica delle release: tutte le prove superate ($($PSVersionTable.PSVersion))"
