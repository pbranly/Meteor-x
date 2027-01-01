$ErrorActionPreference = 'Stop'
$repository = 'pbranly/Meteor-x'

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    throw 'GitHub CLI (gh) est nécessaire. Le lancement reste disponible dans GitHub Actions.'
}

$latest = gh release view --repo $repository --json tagName --jq .tagName
if ($LASTEXITCODE -ne 0) { throw 'Impossible de lire la dernière release GitHub.' }
Write-Host "Dernière release publiée : $latest"
$version = (Read-Host 'Nouvelle version sans v (exemple 2027.1.0)').Trim()
if ($version -notmatch '^[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}$') {
    throw 'La version doit avoir trois parties numériques, par exemple 2027.1.0.'
}
if ("v$version" -eq $latest) { throw 'Cette version est déjà publiée.' }

gh workflow run build-packages.yml --repo $repository --ref main -f "version=$version"
if ($LASTEXITCODE -ne 0) { throw 'Le lancement du workflow a échoué.' }
Write-Host "Workflow demandé pour $version. Suivi : https://github.com/$repository/actions"
