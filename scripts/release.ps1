<#
Releases Maneframe with one command. Works in Windows PowerShell 5.1 and in PowerShell 7.

    powershell -ExecutionPolicy Bypass -File scripts\release.ps1 -Version v0.4.0 [-Models C:\AI\models] [-DryRun]

Checks the repository and this PC, tags, builds the zip (package.ps1), checks it with the real model (check_package.py),
asks, and only then pushes the tag and creates the GitHub release. A stop before the push removes the tag again. Running it
again continues where that is safe (build\release-state.json). -DryRun publishes nothing, asks nothing and, on a branch
other than main, only notes what a real release from main would still need. Tested by scripts\test_release.ps1.
#>
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [string]$Models = 'C:\AI\models',
    [switch]$DryRun,
    [string]$Python   # the tests pass a stand-in; default: the backend venv
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = Join-Path $root 'backend\venv\Scripts\python.exe' }
$Models = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Models)
$build = Join-Path $root 'build'
$stateFile = Join-Path $build 'release-state.json'
$zipName = "maneframe-$Version-win64.zip"
$zip = Join-Path $build $zipName
$notesSource = "docs\releases\$Version.md"
$notesBuilt = Join-Path $build "release-notes-$Version.md"

function Invoke-Tool($exe, [string[]]$argList) {
    $ErrorActionPreference = 'Continue'   # git and gh write progress to stderr; the exit code decides
    $out = & $exe @argList
    if ($LASTEXITCODE -ne 0) { throw "'$exe $($argList -join ' ')' failed (exit $LASTEXITCODE)" }
    $out
}

function Confirm-Yes($question) { "$(Read-Host "$question [y/N]")".Trim() -match '^(y|yes)$' }

function Save-State {
    New-Item -ItemType Directory -Force $build | Out-Null
    $state | ConvertTo-Json | Set-Content -Path $stateFile -Encoding UTF8
}

function Read-State {
    $s = [ordered]@{ version = $Version; commit = ''; sha256 = ''; warnings = @(); tagged = ''; publishing = $false; verified = $false }
    if (Test-Path $stateFile) {
        try { $old = Get-Content $stateFile -Raw | ConvertFrom-Json } catch { $old = $null }   # unreadable: start over
        if ($old -and $old.version -eq $Version) {
            foreach ($key in @($s.Keys)) { if ($null -ne $old.$key) { $s[$key] = $old.$key } }
        }
    }
    $s
}

# The commit the tag points at on GitHub, or nothing. An annotated tag has a second "^{}" line with the commit.
function Get-RemoteTagCommit {
    $lines = @(Invoke-Tool git @('ls-remote', '--tags', 'origin', "refs/tags/$Version", "refs/tags/$Version^{}"))
    $line = @($lines | Where-Object { $_ -like '*^{}' }) + @($lines) | Select-Object -First 1
    if ($line) { ($line -split '\s+')[0] }
}

function Get-Release {
    $list = (Invoke-Tool gh @('release', 'list', '--limit', '100', '--json', 'tagName,isDraft')) -join "`n" | ConvertFrom-Json
    $list
}

function Get-ZipHash { (Get-FileHash $zip -Algorithm SHA256).Hash }

# Every check returns what is wrong, or nothing. All of them run, so one run shows everything there is to fix.
function Test-Ready($head) {
    $bad = New-Object Collections.Generic.List[string]
    $later = New-Object Collections.Generic.List[string]
    function Add-Check($list, [scriptblock]$check) {
        try { $problem = & $check } catch { $problem = $_.Exception.Message }
        if ($problem) { $list.Add([string]$problem) }
    }
    $branch = "$(Invoke-Tool git @('rev-parse', '--abbrev-ref', 'HEAD'))"
    $mainOnly = $bad
    if ($DryRun -and $branch -ne 'main') { $mainOnly = $later }

    Add-Check $mainOnly { if ($branch -ne 'main') { "You are on the branch '$branch'. Switch with: git switch main" } }
    Add-Check $bad {
        # An untracked file elsewhere cannot end up in the zip; one in these folders can.
        $changed = @(Invoke-Tool git @('status', '--porcelain', '--untracked-files=all') |
                Where-Object { $_ -and ($_ -notlike '`?`? *' -or $_ -match '^\?\? "?(backend|frontend|packaging|scripts)/') })
        if ($changed.Count) { "There are changes that are not committed: $(($changed | ForEach-Object { $_.Substring(3) }) -join ', ')" }
    }
    Add-Check $mainOnly {
        Invoke-Tool git @('fetch', '--quiet', 'origin', 'main') | Out-Null
        if ($head -ne "$(Invoke-Tool git @('rev-parse', 'origin/main'))") { 'This copy is not level with origin/main. Run: git pull' }
    }
    Add-Check $mainOnly {
        $json = (Invoke-Tool gh @('run', 'list', '--workflow', 'ci.yml', '--commit', $head, '--limit', '10', '--json', 'status,conclusion')) -join "`n"
        $parsed = $json | ConvertFrom-Json
        $last = @($parsed) | Select-Object -First 1
        if (-not $last) { 'CI has not run for this commit.' }
        elseif ($last.status -ne 'completed') { 'CI is still running for this commit. Try again when it is done.' }
        elseif ($last.conclusion -ne 'success') { "CI did not pass for this commit ($($last.conclusion))." }
    }
    Add-Check $bad { if (-not (Test-Path (Join-Path $root $notesSource))) { "$notesSource (the release text) is missing." } }
    Add-Check $bad {
        $dated = '^##\s+' + [regex]::Escape($Version) + '(\s.*)?\b\d{4}-\d{2}-\d{2}\b'
        if (-not (Select-String -Path (Join-Path $root 'CHANGELOG.md') -Pattern $dated -Quiet)) { "CHANGELOG.md has no '## $Version' heading with a date (YYYY-MM-DD)." }
    }
    Add-Check $bad {
        $releases = @(Get-Release)
        if ($releases | Where-Object { $_.tagName -eq $Version }) { "The release $Version already exists on GitHub." }
        $new = [version]$Version.Substring(1)
        $newest = $releases | Where-Object { -not $_.isDraft -and $_.tagName -match '^v\d+\.\d+\.\d+$' -and $_.tagName -ne $Version } |
            ForEach-Object { [version]$_.tagName.Substring(1) } | Sort-Object -Descending | Select-Object -First 1
        if ($newest -and $new -le $newest) { "$Version is not higher than the last release, v$newest." }
    }
    Add-Check $bad { if (Invoke-Tool git @('tag', '-l', $Version)) { "The tag $Version already exists on this PC. If nothing uses it: git tag -d $Version" } }
    Add-Check $bad { if (Get-RemoteTagCommit) { "The tag $Version already exists on GitHub." } }
    Add-Check $bad {
        $ErrorActionPreference = 'Continue'
        $null = & gh auth status
        if ($LASTEXITCODE -ne 0) { 'gh is not signed in. Run: gh auth login' }
    }
    Add-Check $bad {
        $free = (Get-PSDrive -Name (Split-Path -Qualifier $root).TrimEnd(':')).Free
        if ($free -lt 5GB) { 'Less than 5 GB is free on the drive with this folder ({0:N1} GB).' -f ($free / 1GB) }
    }
    Add-Check $bad {
        $running = @(Get-CimInstance Win32_Process -Filter "Name='llama-server.exe' OR Name='python.exe' OR Name='pythonw.exe'" | Where-Object {
                $_.Name -eq 'llama-server.exe' -or $_.CommandLine -match '\\python\\python\.exe"?\s.*launcher\.py' -or
                ($_.CommandLine -match 'app\.main:app' -and "$($_.CommandLine) $($_.ExecutablePath)" -match 'maneframe')
            })
        if ($running.Count) { "Close Maneframe and any other llama-server first. Running: $(($running | ForEach-Object { "$($_.Name) (process $($_.ProcessId))" }) -join ', ')" }
    }
    Add-Check $bad { if (-not (Get-Command $Python -ErrorAction SilentlyContinue)) { "No Python at $Python. See README Quickstart." } }
    Add-Check $bad { if (-not (Test-Path $Models -PathType Container)) { "The models folder $Models does not exist. Pass -Models <folder>." } }

    foreach ($p in $later) { Write-Host "  note, a real release would stop here: $p" -ForegroundColor Yellow }
    if ($bad.Count) {
        foreach ($p in $bad) { Write-Host "  FAILED: $p" -ForegroundColor Red }
        throw "$($bad.Count) check(s) failed."
    }

    $unreleased = @()
    $inside = $false
    foreach ($line in Get-Content (Join-Path $root 'CHANGELOG.md') -Encoding UTF8) {
        if ($line -match '^##\s') { $inside = $line -match '^##\s+\[?Unreleased' }
        elseif ($inside -and $line.Trim()) { $unreleased += $line }
    }
    if ($unreleased.Count) {
        Write-Host '  CHANGELOG.md still lists this under Unreleased:' -ForegroundColor Yellow
        $unreleased | ForEach-Object { Write-Host "    $_" }
        if (-not $DryRun -and -not (Confirm-Yes "  Release $Version without it?")) { throw 'Stopped at what is listed under Unreleased.' }
    }
}

function Test-Zip {
    $lines = New-Object Collections.Generic.List[string]
    $ErrorActionPreference = 'Continue'
    & $Python (Join-Path $root 'scripts\check_package.py') $zip --models $Models | ForEach-Object { Write-Host "  $_"; $lines.Add("$_") }
    if ($LASTEXITCODE -ne 0 -or ($lines -cmatch '^FAIL ')) { throw 'The check of the zip FAILED (above).' }
    $lines -cmatch '^WARN '
}

function Publish-Release($sha) {
    if (-not (Test-Path $notesBuilt)) {
        $text = (Get-Content (Join-Path $root $notesSource) -Raw -Encoding UTF8).TrimEnd()
        [IO.File]::WriteAllText($notesBuilt, "$text`n`nSHA256: $sha`n", (New-Object Text.UTF8Encoding($false)))
    }
    Invoke-Tool gh @('release', 'create', $Version, $zip, '--title', "Maneframe $Version", '--notes-file', $notesBuilt, '--latest', '--verify-tag') | Out-Null
}

function Test-Download($sha) {
    $temp = Join-Path ([IO.Path]::GetTempPath()) ('maneframe-release-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory $temp | Out-Null
    try {
        Invoke-Tool gh @('release', 'download', $Version, '--pattern', $zipName, '--dir', $temp) | Out-Null
        $got = (Get-FileHash (Join-Path $temp $zipName) -Algorithm SHA256).Hash
    }
    finally { Remove-Item -Recurse -Force $temp }
    if ($got -ne $sha) {
        throw "The zip on GitHub differs from the one built here (got $got, built $sha). Take the release down with: gh release delete $Version --yes"
    }
}

$code = 1
$madeTag = $false
$keepTag = $false
$state = $null
Push-Location $root
try {
    if ($Version -notmatch '^v\d+\.\d+\.\d+$') { throw "-Version must look like v0.4.0, not '$Version'." }
    $state = Read-State

    # A run that was killed outright (window closed) could not remove its tag. Remove it if it was ours and never pushed.
    if ($state.tagged -and (Invoke-Tool git @('tag', '-l', $Version)) -and -not (Get-RemoteTagCommit) -and
        "$(Invoke-Tool git @('rev-list', '-n', '1', $Version))" -eq $state.tagged) {
        Invoke-Tool git @('tag', '-d', $Version) | Out-Null
        Write-Host "Removed the tag $Version that an interrupted run left on this PC."
    }

    # Resume: an earlier run pushed the tag for a checked zip but did not finish.
    $resume = -not $DryRun -and $state.publishing -and -not $state.verified -and (Get-RemoteTagCommit) -eq $state.commit
    if ($resume) {
        $keepTag = $true
        Write-Host "An earlier run already pushed the tag $Version. Continuing from there."
        if (-not (Test-Path $zip) -or (Get-ZipHash) -ne $state.sha256) {
            throw "The checked zip is gone or has changed. Remove the tag with 'git push origin :refs/tags/$Version' and 'git tag -d $Version', then run this again."
        }
        $release = @(Get-Release) | Where-Object { $_.tagName -eq $Version }
        if ($release -and $release.isDraft) { throw "An unfinished draft release is on GitHub. Remove it with 'gh release delete $Version --yes', then run this again." }
    }
    else {
        $release = $null
        Write-Host '1/7 Checking the repository, GitHub and this PC'
        $head = "$(Invoke-Tool git @('rev-parse', 'HEAD'))"
        Test-Ready $head

        Write-Host "2/7 Tagging this commit as $Version, on this PC only"
        Invoke-Tool git @('tag', '-a', $Version, '-m', "Maneframe $Version") | Out-Null
        $madeTag = $true
        $reuse = $state.commit -eq $head -and $state.sha256 -and (Test-Path $zip) -and (Get-ZipHash) -eq $state.sha256
        if (-not $reuse) { $state.commit = $head; $state.sha256 = ''; $state.warnings = @() }
        $state.tagged = $head; $state.publishing = $false; $state.verified = $false
        Remove-Item -Force $notesBuilt -ErrorAction SilentlyContinue
        Save-State

        if ($reuse) {
            Write-Host '3/7 The zip was already built from this commit and passed; not building it again'
            Write-Host '4/7 Not checking it again'
            $warnings = @($state.warnings)
            $warnings | ForEach-Object { Write-Host "  $_" }
        }
        else {
            Write-Host '3/7 Building the zip (scripts\package.ps1, a few minutes)'
            Remove-Item -Force $zip -ErrorAction SilentlyContinue
            $global:LASTEXITCODE = 0
            & (Join-Path $root 'scripts\package.ps1')
            if ($LASTEXITCODE -ne 0 -or -not (Test-Path $zip)) { throw "package.ps1 did not build $zipName (above)." }
            Set-Location $root
            Write-Host '4/7 Checking the zip with the real model (scripts\check_package.py, about 5 minutes)'
            $warnings = @(Test-Zip)
        }
        if ($warnings.Count -and -not $DryRun -and -not (Confirm-Yes "  The check warned $($warnings.Count) time(s), see above. Go on anyway?")) {
            $state.sha256 = ''
            Save-State
            throw 'Stopped at the warnings. The next run builds and checks again.'
        }
        $state.sha256 = Get-ZipHash
        $state.warnings = @($warnings | ForEach-Object { "$_" })
        Save-State
    }

    $sha = $state.sha256
    Write-Host '5/7 What would be published'
    Write-Host "  version:  $Version (commit $($state.commit))"
    Write-Host ('  zip:      {0}, {1:N1} MB' -f $zip, ((Get-Item $zip).Length / 1MB))
    Write-Host "  SHA256:   $sha"
    Write-Host "  warnings: $(@($state.warnings).Count)"
    Write-Host '  release text:'
    $shown = $notesSource
    if ($resume -and (Test-Path $notesBuilt)) { $shown = "build\release-notes-$Version.md" }
    Get-Content (Join-Path $root $shown) -Encoding UTF8 | ForEach-Object { Write-Host "    $_" }

    if ($DryRun) {
        Write-Host 'DryRun: nothing was published.' -ForegroundColor Green
    }
    else {
        if (-not $release) {
            if (-not (Confirm-Yes 'Publish this?')) { throw 'You did not say yes. Nothing was published.' }
            Write-Host "6/7 Pushing the tag and creating the GitHub release $Version"
            if (-not $resume) {
                $state.publishing = $true
                Save-State
                Invoke-Tool git @('push', 'origin', "refs/tags/$Version") | Out-Null
                $keepTag = $true
            }
            try { Publish-Release $sha }
            catch { throw "$($_.Exception.Message). The tag is on GitHub; run the same command again to finish." }
        }
        Write-Host '7/7 Downloading the zip from the release and comparing it'
        Test-Download $sha
        $state.verified = $true
        Save-State
        Write-Host "Released $Version. The downloaded zip matches." -ForegroundColor Green
        try { Invoke-Tool gh @('release', 'view', $Version, '--web') | Out-Null }
        catch { Write-Host "Could not open the release page: $($_.Exception.Message)" }
    }
    $code = 0
}
catch {
    Write-Host "STOPPED: $($_.Exception.Message)" -ForegroundColor Red
}
finally {
    if ($madeTag -and -not $keepTag) {
        try {
            Set-Location $root
            Invoke-Tool git @('tag', '-d', $Version) | Out-Null
            $state.tagged = ''
            Save-State
            Write-Host "Removed the tag $Version from this PC again."
        }
        catch { Write-Host "Could not remove the tag; run: git tag -d $Version" -ForegroundColor Red }
    }
    Pop-Location
}
exit $code
