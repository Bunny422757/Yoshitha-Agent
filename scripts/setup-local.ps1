$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$target = Join-Path $root '.env'
if (Test-Path -LiteralPath $target) {
    Write-Host 'Using the existing .env file.'
    exit 0
}
$generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $names = @('POSTGRES_ADMIN_PASSWORD', 'POSTGRES_APP_PASSWORD', 'REDIS_PASSWORD')
    $lines = foreach ($name in $names) {
        $bytes = New-Object byte[] 32
        $generator.GetBytes($bytes)
        $secret = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
        "$name=$secret"
    }
    [IO.File]::WriteAllLines($target, [string[]] $lines)
    Write-Host 'Created .env with unique local service passwords.'
} finally {
    $generator.Dispose()
}
