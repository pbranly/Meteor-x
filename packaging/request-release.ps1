$ErrorActionPreference = 'Stop'
$repository = 'pbranly/Meteor-x'

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    throw 'GitHub CLI (gh) est nécessaire. Le lancement reste disponible dans GitHub Actions.'
}

$releaseJson = gh release view --repo $repository --json name,tagName,url
if ($LASTEXITCODE -ne 0) { throw 'Impossible de lire la dernière release GitHub.' }
$latest = $releaseJson | ConvertFrom-Json
$latestVersion = $latest.tagName -replace '^v', ''
Write-Host "Dernière version publiée : $latestVersion"
Write-Host $latest.name
Write-Host $latest.url
$version = (Read-Host 'Nouvelle version sans v (exemple 2027.1.0)').Trim()
if ($version -notmatch '^[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}$') {
    throw 'La version doit avoir trois parties numériques, par exemple 2027.1.0.'
}
if ("v$version" -eq $latest.tagName) { throw 'Cette version est déjà publiée.' }

gh workflow run build-packages.yml --repo $repository --ref main -f "version=$version"
if ($LASTEXITCODE -ne 0) { throw 'Le lancement du workflow a échoué.' }
Write-Host "Workflow demandé pour $version. Suivi : https://github.com/$repository/actions"
