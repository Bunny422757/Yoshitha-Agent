$localConfigPath = Join-Path (Split-Path -Parent $PSScriptRoot) '.env'
if (-not (Test-Path -LiteralPath $localConfigPath)) {
    throw 'Run scripts/setup-local.ps1 first.'
}
$localSecrets = ConvertFrom-StringData (Get-Content -LiteralPath $localConfigPath -Raw)
foreach ($localKey in @('POSTGRES_ADMIN_PASSWORD', 'POSTGRES_APP_PASSWORD', 'REDIS_PASSWORD')) {
    if ($localSecrets[$localKey] -notmatch '^[a-zA-Z0-9_-]{24,}$' -or $localSecrets[$localKey] -like 'REPLACE_*') {
        throw "Set a strong URL-safe value for $localKey in .env."
    }
}
$env:YA_DATABASE_URL = "postgresql+psycopg://yoshitha_app:$($localSecrets.POSTGRES_APP_PASSWORD)@127.0.0.1:55432/yoshitha"
$env:YA_MIGRATION_DATABASE_URL = "postgresql+psycopg://yoshitha_migrator:$($localSecrets.POSTGRES_ADMIN_PASSWORD)@127.0.0.1:55432/yoshitha"
$env:YA_REDIS_URL = "redis://:$($localSecrets.REDIS_PASSWORD)@127.0.0.1:56379/0"
$env:YA_ALLOWED_ORIGINS = '["http://127.0.0.1:5173","http://localhost:5173"]'
$env:YA_SECURE_COOKIE = 'false'
Remove-Variable localSecrets, localKey, localConfigPath
