# Builds a zip for VPS upload. Messages are ASCII on purpose: Windows PowerShell
# 5.1 reads .ps1 as ANSI unless the file has a BOM.
#
#   .\deploy\vps\package.ps1                     # no state/ history
#   .\deploy\vps\package.ps1 -IncludeState       # with state/ (dedup, queue, backlog)
#   .\deploy\vps\package.ps1 -OutFile D:\gnm.zip
#
# The archive contains .env with real keys - do not publish it.
[CmdletBinding()]
param(
    [string]$OutFile = "",
    [switch]$IncludeState
)

$ErrorActionPreference = "Stop"

$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not $OutFile) { $OutFile = Join-Path $root "gaming-news-mas-vps.zip" }
$OutFile = [System.IO.Path]::GetFullPath($OutFile)

if (-not (Test-Path (Join-Path $root ".env"))) {
    throw "No .env found - services will not start without it."
}

$staging = Join-Path $env:TEMP ("gnm-package-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $staging -Force | Out-Null

function Copy-Tree {
    param(
        [string]$Source,
        [string]$Destination,
        [string[]]$ExcludeDirs = @(),
        [string[]]$ExcludeFiles = @()
    )
    $null = New-Item -ItemType Directory -Path $Destination -Force
    $robocopyArgs = @($Source, $Destination, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP")
    if ($ExcludeDirs.Count) { $robocopyArgs += "/XD"; $robocopyArgs += $ExcludeDirs }
    if ($ExcludeFiles.Count) { $robocopyArgs += "/XF"; $robocopyArgs += $ExcludeFiles }
    robocopy @robocopyArgs | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed with code $LASTEXITCODE for $Source" }
}

try {
    Write-Host "Packing..."
    foreach ($dir in @("core", "harness", "scripts", "config", "deploy", "assets")) {
        $src = Join-Path $root $dir
        if (Test-Path $src) {
            Copy-Tree -Source $src -Destination (Join-Path $staging $dir) `
                -ExcludeDirs @("__pycache__", ".pytest_cache", "dist") `
                -ExcludeFiles @("*.pyc", "*.zip", "*.log")
        }
    }

    foreach ($file in @("README.md", "requirements.txt", ".env", ".env.example")) {
        $src = Join-Path $root $file
        if (Test-Path $src) { Copy-Item $src (Join-Path $staging $file) -Force }
    }

    if ($IncludeState) {
        Copy-Tree -Source (Join-Path $root "state") -Destination (Join-Path $staging "state") `
            -ExcludeDirs @("__pycache__") `
            -ExcludeFiles @("*.lock", "shutdown*.flag", "*.tmp")
        Write-Host "  state/ included (locks and flags excluded)"
    } else {
        $null = New-Item -ItemType Directory -Path (Join-Path $staging "state") -Force
    }

    # bash and systemd cannot handle CRLF in scripts and unit files.
    Get-ChildItem -Path $staging -Recurse -Include *.sh, *.service | ForEach-Object {
        $text = [System.IO.File]::ReadAllText($_.FullName)
        $text = $text -replace "`r`n", "`n"
        [System.IO.File]::WriteAllText($_.FullName, $text, (New-Object System.Text.UTF8Encoding($false)))
    }

    if (Test-Path $OutFile) { Remove-Item $OutFile -Force }

    # Compress-Archive in PowerShell 5.1 stores paths with "\", which Linux unzip
    # keeps as literal characters. Build the archive with forward slashes.
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zipStream = [System.IO.File]::Open($OutFile, [System.IO.FileMode]::Create)
    try {
        $archive = New-Object System.IO.Compression.ZipArchive(
            $zipStream, [System.IO.Compression.ZipArchiveMode]::Create
        )
        try {
            Get-ChildItem -Path $staging -Recurse -File | ForEach-Object {
                $relative = $_.FullName.Substring($staging.Length + 1) -replace "\\", "/"
                $entry = $archive.CreateEntry(
                    $relative, [System.IO.Compression.CompressionLevel]::Optimal
                )
                $entryStream = $entry.Open()
                try {
                    $fileStream = [System.IO.File]::OpenRead($_.FullName)
                    try { $fileStream.CopyTo($entryStream) }
                    finally { $fileStream.Dispose() }
                }
                finally { $entryStream.Dispose() }
            }
        }
        finally { $archive.Dispose() }
    }
    finally { $zipStream.Dispose() }

    $size = [math]::Round((Get-Item $OutFile).Length / 1MB, 2)
    Write-Host ""
    Write-Host "Done: $OutFile ($size MB)"
    Write-Host "Archive contains .env and no .venv/logs/backups."
    Write-Host ""
    Write-Host "Upload (replace SERVER with your host):"
    Write-Host "  scp `"$OutFile`" ubuntu@SERVER:~/gnm.zip"
}
finally {
    Remove-Item $staging -Recurse -Force -ErrorAction SilentlyContinue
}
