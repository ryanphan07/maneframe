<#
Tests scripts\release.ps1 with stand-ins: no git, GitHub, build, model or keyboard is touched.

    powershell -ExecutionPolicy Bypass -File scripts\test_release.ps1

A copy of release.ps1 runs in a temp folder. git, gh, Read-Host, Get-CimInstance, Get-PSDrive and Python are functions
here (a function wins over a program of the same name); package.ps1 is a small script that writes a fake zip.
#>
$ErrorActionPreference = 'Stop'

# Syntax first: a script that does not parse fails here with its line.
foreach ($name in 'release.ps1', 'package.ps1', 'test_release.ps1') {
    $errors = $null
    $null = [Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot $name), [ref]$null, [ref]$errors)
    if ($errors) { Write-Host "$name does not parse: $($errors[0].Message) (line $($errors[0].Extent.StartLineNumber))"; exit 1 }
}

function git {
    $a = $args
    $line = $a -join ' '
    $global:Fake.calls.Add("git $line")
    $global:LASTEXITCODE = 0
    switch -Wildcard ($line) {
        'rev-parse --abbrev-ref HEAD' { $Fake.branch }
        'rev-parse HEAD' { $Fake.head }
        'rev-parse origin/main' { $Fake.originMain }
        'status --porcelain*' { $Fake.status }
        'fetch *' { }
        'tag -l *' { if ($Fake.localTags.ContainsKey($a[2])) { $a[2] } }
        'tag -a *' { $Fake.localTags[$a[2]] = $Fake.head }
        'tag -d *' { $Fake.localTags.Remove($a[2]) }
        'rev-list -n 1 *' { $Fake.localTags[$a[3]] }
        'ls-remote *' { if ($Fake.remoteTag) { "1111`trefs/tags/v0.4.0"; "$($Fake.remoteTag)`trefs/tags/v0.4.0^{}" } }
        'push origin refs/tags/*' { $Fake.remoteTag = $Fake.head }
        default { throw "the test has no answer for: git $line" }
    }
}

function gh {
    $a = $args
    $line = $a -join ' '
    $global:Fake.calls.Add("gh $line")
    $global:LASTEXITCODE = 0
    switch -Wildcard ($line) {
        'auth status' { }
        'run list *' { ConvertTo-Json -InputObject @(@{ status = 'completed'; conclusion = $Fake.ci }) -Compress }
        'release list *' { ConvertTo-Json -InputObject @($Fake.releases) -Compress }
        'release create *' {
            if ($Fake.createFails) { $global:LASTEXITCODE = 1; return }
            $Fake.notes = Get-Content $a[[array]::IndexOf($a, '--notes-file') + 1] -Raw
            $Fake.published = $a[3]
            $Fake.releases += @{ tagName = $a[2]; isDraft = $false }
        }
        'release download *' {
            $to = Join-Path $a[[array]::IndexOf($a, '--dir') + 1] (Split-Path $Fake.published -Leaf)
            Copy-Item $Fake.published $to
            if ($Fake.corruptDownload) { Add-Content $to 'x' }
        }
        'release view * --web' { }
        default { throw "the test has no answer for: gh $line" }
    }
}

function Read-Host($prompt) {
    $global:Fake.asked.Add($prompt)
    if ($Fake.answers.Count) { $Fake.answers.Dequeue() } else { '' }
}
function Get-CimInstance { $global:Fake.processes }
function Get-PSDrive { @{ Free = $global:Fake.free } }
function Invoke-FakePython {
    $global:Fake.calls.Add('check')
    $global:LASTEXITCODE = $Fake.checkExit
    $Fake.checkOutput
}

function New-Repo {
    $repo = Join-Path ([IO.Path]::GetTempPath()) ('release test ' + [guid]::NewGuid().ToString('N'))
    foreach ($d in 'scripts', 'docs\releases', 'models') { New-Item -ItemType Directory -Force (Join-Path $repo $d) | Out-Null }
    Copy-Item (Join-Path $PSScriptRoot 'release.ps1') (Join-Path $repo 'scripts')
    Set-Content (Join-Path $repo 'docs\releases\v0.4.0.md') 'The release text.'
    Set-Content (Join-Path $repo 'CHANGELOG.md') @('# Changelog', '', '## v0.4.0 (2026-12-24)', '', '- A change.')
    Set-Content (Join-Path $repo 'scripts\package.ps1') @'
$global:Fake.builds++
$build = Join-Path (Split-Path -Parent $PSScriptRoot) 'build'
New-Item -ItemType Directory -Force $build | Out-Null
Set-Content (Join-Path $build 'maneframe-v0.4.0-win64.zip') "zip number $($global:Fake.builds)"
'@
    $global:Fake = @{
        calls = New-Object Collections.Generic.List[string]; asked = New-Object Collections.Generic.List[string]
        answers = New-Object Collections.Generic.Queue[string]; builds = 0
        branch = 'main'; head = 'aaaa'; originMain = 'aaaa'; status = @(); ci = 'success'
        localTags = @{}; remoteTag = $null; releases = @(@{ tagName = 'v0.3.1'; isDraft = $false })
        processes = @(); free = 100GB; checkExit = 0; checkOutput = @('PASS 1. running', 'OK in 1 s')
        createFails = $false; corruptDownload = $false; published = $null; notes = $null
    }
    $repo
}

function Invoke-Release($repo, [string[]]$say = @(), [switch]$DryRun) {
    foreach ($s in $say) { $Fake.answers.Enqueue($s) }
    $text = & (Join-Path $repo 'scripts\release.ps1') -Version v0.4.0 -Models (Join-Path $repo 'models') -Python Invoke-FakePython -DryRun:$DryRun *>&1 | Out-String
    @{ code = $LASTEXITCODE; text = $text }
}

$script:failures = 0
function Assert($condition, $what) {
    if (-not $condition) { $script:failures++; Write-Host "    not true: $what" -ForegroundColor Red }
}
function Get-Pushes { @($Fake.calls | Where-Object { $_ -like 'git push*' }) }
function Test-Unpublished($run) {
    Assert ($run.code -eq 1) 'the run exits 1'
    Assert ((Get-Pushes).Count -eq 0) 'nothing was pushed'
    Assert (-not $Fake.published) 'no release was created'
    Assert ($Fake.localTags.Count -eq 0) 'no tag is left on this PC'
}
function Test-Case($name, [scriptblock]$body) {
    $before = $script:failures
    $repo = New-Repo
    $run = $null
    try { . $body }
    catch { $script:failures++; Write-Host "    error: $($_.Exception.Message)" -ForegroundColor Red }
    finally { Remove-Item -Recurse -Force $repo }
    if ($script:failures -eq $before) { Write-Host "pass  $name" }
    else {
        Write-Host "FAIL  $name" -ForegroundColor Red
        if ($run) { Write-Host $run.text }
    }
}

Test-Case 'a yes publishes, in order, with the checksum in the text' {
    $run = Invoke-Release $repo -say 'y'
    Assert ($run.code -eq 0) 'the run exits 0'
    $order = @($Fake.calls | Where-Object { $_ -match '^(git tag -a|git push|gh release create|gh release download|gh release view|check)' } |
            ForEach-Object { ($_ -split ' ')[0..2] -join ' ' })
    Assert (($order -join ',') -eq 'git tag -a,check,git push origin,gh release create,gh release download,gh release view') "order was $($order -join ',')"
    $sha = (Get-FileHash (Join-Path $repo 'build\maneframe-v0.4.0-win64.zip') -Algorithm SHA256).Hash
    Assert ($Fake.notes -match 'The release text\.' -and $Fake.notes -match "SHA256: $sha") 'the release text has the checksum'
    Assert ($Fake.localTags.Count -eq 1) 'the released tag stays'
}

Test-Case 'a failed check of the zip removes the tag' {
    $Fake.checkExit = 1; $Fake.checkOutput = @('FAIL 4. the job failed', 'FAILED in 1 s')
    $run = Invoke-Release $repo -say 'y'
    Test-Unpublished $run
    Assert ($Fake.calls -contains 'git tag -d v0.4.0') 'the tag it made was removed'
}

Test-Case 'a failed build removes the tag' {
    Set-Content (Join-Path $repo 'scripts\package.ps1') 'exit 1'
    $run = Invoke-Release $repo -say 'y'
    Test-Unpublished $run
}

Test-Case 'an old main stops before the tag' {
    $Fake.originMain = 'bbbb'
    $run = Invoke-Release $repo -say 'y'
    Test-Unpublished $run
    Assert ($run.text -match 'not level with origin/main') 'it says main is old'
    Assert ($Fake.builds -eq 0) 'nothing was built'
}

Test-Case 'an existing release stops' {
    $Fake.releases += @{ tagName = 'v0.4.0'; isDraft = $false }
    $run = Invoke-Release $repo -say 'y'
    Assert ($run.code -eq 1 -and $run.text -match 'already exists') 'it stops and says so'
    Assert ($Fake.builds -eq 0 -and (Get-Pushes).Count -eq 0 -and $Fake.localTags.Count -eq 0) 'nothing was done'
}

Test-Case 'every failed check is listed at once' {
    $Fake.branch = 'other'; $Fake.ci = 'failure'; $Fake.free = 1GB; $Fake.status = @(' M backend/app/main.py')
    $Fake.processes = @(@{ Name = 'llama-server.exe'; ProcessId = 7; CommandLine = 'llama-server'; ExecutablePath = '' })
    $Fake.releases = @(@{ tagName = 'v0.5.0'; isDraft = $false })
    Set-Content (Join-Path $repo 'CHANGELOG.md') '## v0.4.0'
    $run = Invoke-Release $repo
    Test-Unpublished $run
    foreach ($want in "branch 'other'", 'not committed', 'CI did not pass', 'with a date', 'not higher', '5 GB', 'llama-server.exe \(process 7\)') {
        Assert ($run.text -match $want) "it reports: $want"
    }
}

Test-Case 'an untracked file outside the packaged folders does not block, one inside does' {
    $Fake.status = @('?? "Some Shortcut.lnk"')
    $run = Invoke-Release $repo -DryRun
    Assert ($run.code -eq 0) 'a stray file in the root is fine'
    $Fake.status = @('?? backend/app/new.py')
    $run = Invoke-Release $repo -DryRun
    Assert ($run.code -eq 1) 'a new file in backend/ stops'
}

Test-Case '"n" publishes nothing, and the second run skips the build' {
    $run = Invoke-Release $repo -say 'n'
    Test-Unpublished $run
    $run = Invoke-Release $repo -say 'y'
    Assert ($run.code -eq 0) 'the second run publishes'
    Assert ($Fake.builds -eq 1) "built once, not $($Fake.builds) times"
    Assert (@($Fake.calls | Where-Object { $_ -eq 'check' }).Count -eq 1) 'checked once'
}

Test-Case 'a new commit is built again' {
    $run = Invoke-Release $repo -say 'n'
    $Fake.head = 'cccc'; $Fake.originMain = 'cccc'
    $run = Invoke-Release $repo -say 'n'
    Assert ($Fake.builds -eq 2) 'built twice'
}

Test-Case 'a warning is asked about; "n" stops and the next run checks again' {
    $Fake.checkOutput = @('WARN 4. no audio', 'OK in 1 s')
    $run = Invoke-Release $repo -say 'n'
    Test-Unpublished $run
    Assert ($Fake.asked.Count -eq 1 -and $Fake.asked[0] -match 'warned') 'the warning was asked about'
    $run = Invoke-Release $repo -say 'y', 'y'
    Assert ($run.code -eq 0 -and $Fake.builds -eq 2) 'built again, then published'
}

Test-Case 'something under Unreleased is shown and asked about' {
    Add-Content (Join-Path $repo 'CHANGELOG.md') @('', '## Unreleased', '', '- Not in a version yet.')
    $run = Invoke-Release $repo -say 'n'
    Test-Unpublished $run
    Assert ($run.text -match 'Not in a version yet' -and $Fake.builds -eq 0) 'shown, and stopped before the build'
}

Test-Case 'DryRun on a branch asks nothing, publishes nothing and removes its tag' {
    $Fake.branch = 's95'; $Fake.originMain = 'bbbb'; $Fake.ci = 'failure'; $Fake.checkOutput = @('WARN 4. no audio')
    $run = Invoke-Release $repo -DryRun
    Assert ($run.code -eq 0) 'exits 0'
    Assert ($Fake.asked.Count -eq 0) 'asked nothing'
    Assert ($run.text -match 'a real release would stop here' -and $run.text -match 'warnings: 1') 'notes and warning shown'
    Assert ((Get-Pushes).Count -eq 0 -and -not $Fake.published -and $Fake.localTags.Count -eq 0) 'nothing published or left'
}

Test-Case 'a release that failed after the push is finished by the next run' {
    $Fake.createFails = $true
    $run = Invoke-Release $repo -say 'y'
    Assert ($run.code -eq 1 -and $run.text -match 'run the same command again') 'says how to go on'
    Assert ($Fake.localTags.Count -eq 1) 'the pushed tag stays'
    $Fake.createFails = $false
    $run = Invoke-Release $repo -say 'y'
    Assert ($run.code -eq 0 -and $Fake.published) 'published'
    Assert ($Fake.builds -eq 1 -and (Get-Pushes).Count -eq 1) 'no second build or push'
}

Test-Case 'a download that differs is reported, and the next run compares again' {
    $Fake.corruptDownload = $true
    $run = Invoke-Release $repo -say 'y'
    Assert ($run.code -eq 1 -and $run.text -match 'differs') 'reported'
    $Fake.corruptDownload = $false
    $run = Invoke-Release $repo
    Assert ($run.code -eq 0 -and $Fake.asked.Count -eq 1) 'compared again without asking'
}

Test-Case 'a tag left by a killed run is removed' {
    $run = Invoke-Release $repo -say 'n'
    $state = Get-Content (Join-Path $repo 'build\release-state.json') -Raw | ConvertFrom-Json
    $state.tagged = 'aaaa'
    $state | ConvertTo-Json | Set-Content (Join-Path $repo 'build\release-state.json')
    $Fake.localTags['v0.4.0'] = 'aaaa'
    $run = Invoke-Release $repo -say 'y'
    Assert ($run.code -eq 0 -and $run.text -match 'interrupted run') 'removed, then released'
}

if ($script:failures) { Write-Host "$($script:failures) assertion(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'all release.ps1 tests passed'
exit 0
