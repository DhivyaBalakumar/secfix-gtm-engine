# check.ps1 - one command that checks this repo against the take-home brief.
#   .\check.ps1          quick check (about a minute)
#   .\check.ps1 -Deep    also runs Task 1 twice and compares the two runs
# Run it from the repo root with the venv active.
param([switch]$Deep)

Set-Location $PSScriptRoot
if (-not $env:VIRTUAL_ENV) { Write-Host "Activate the venv first: .\.venv\Scripts\Activate.ps1"; exit 1 }

$script:fails = 0
$script:warns = 0
function Section($title) { Write-Host ""; Write-Host "=== $title ===" }
function Ok($msg)   { Write-Host "  OK   $msg" -ForegroundColor Green }
function Bad($msg)  { Write-Host "  FAIL $msg" -ForegroundColor Red; $script:fails++ }
function Warn($msg) { Write-Host "  WARN $msg" -ForegroundColor Yellow; $script:warns++ }
function Check($cond, $okMsg, $badMsg) { if ($cond) { Ok $okMsg } else { Bad $badMsg } }

Section "Git"
$status = git status --porcelain
Check (-not $status) "working tree clean" "uncommitted changes (run: git status -sb)"
git fetch --quiet 2>$null
$local = git rev-parse HEAD
$remote = git rev-parse "@{u}" 2>$null
Check ($local -eq $remote) "local equals remote ($($local.Substring(0,7)))" "local and remote differ (git push?)"

Section "Secrets"
git check-ignore -q .env
Check ($LASTEXITCODE -eq 0) ".env is git-ignored" ".env is NOT git-ignored"
$revs = git rev-list --all
$hits = git grep -l -E "sk-ant-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{20,}|AQ\.[A-Za-z0-9_-]{20,}" $revs 2>$null
Check (-not $hits) "no key patterns in any commit" "key-like text found in: $($hits -join ', ')"

Section "Deliverables the brief asks for"
foreach ($f in @("outputs\task1\accounts.csv", "outputs\task1\contacts.csv", "README.md", "docs\task3_launch.md", "docs\lead-pipeline.png")) {
    Check (Test-Path $f) "exists: $f" "missing: $f"
}
$pdf = Get-ChildItem outputs\task2 -Filter *.pdf -ErrorAction SilentlyContinue
Check ([bool]$pdf) "Task 2 one-pager PDF exists" "no PDF in outputs\task2"

Section "Excel (UTF-8 with BOM, umlauts)"
foreach ($f in Get-ChildItem outputs\task1 -Filter *.csv) {
    $b = [System.IO.File]::ReadAllBytes($f.FullName)[0..2]
    Check (($b[0] -eq 0xEF) -and ($b[1] -eq 0xBB) -and ($b[2] -eq 0xBF)) "BOM $($f.Name)" "no BOM in $($f.Name)"
}
$moji = (Select-String -Path outputs\task1\*.csv -Pattern ([string][char]0x00C3) -Encoding UTF8 | Measure-Object).Count
Check ($moji -eq 0) "no garbled characters in the CSVs" "$moji CSV lines contain garbled characters"

Section "README covers what the brief requires"
$readme = Get-Content README.md -Raw -Encoding UTF8
$need = [ordered]@{
    "how to run each task"              = "(?m)^#+ How to run"
    "architecture overview"             = "(?m)^#+ Architecture"
    "decisions and trade-offs"          = "(?m)^#+ Decisions and trade-offs"
    "assumptions"                       = "(?m)^#+ Assumptions"
    "what breaks at 50,000 companies"   = "(?m)^#+ What breaks at 50,000"
    "what you would build next"         = "(?m)^#+ What I would build next"
    "which AI tools were used where"    = "(?m)^#+ Where I used AI"
}
foreach ($k in $need.Keys) { Check ($readme -match $need[$k]) "README section: $k" "README is missing: $k" }

Section "Task 3 (Slack message and Loom)"
$t3 = Get-Content docs\task3_launch.md -Raw -Encoding UTF8
if ($t3 -match "<link>") { Warn "Loom link is still the <link> placeholder in docs\task3_launch.md" } else { Ok "no <link> placeholder left in docs\task3_launch.md" }
if ($readme -match "loom\.com") { Ok "README links the Loom" } else { Warn "README does not link the Loom yet" }

Section "Tests"
python -m pytest -q
Check ($LASTEXITCODE -eq 0) "pytest" "pytest failed"

Section "Verify (the brief's rules against the real outputs)"
python -m gtm verify
Check ($LASTEXITCODE -eq 0) "verify: task1 and task2 passed" "verify failed"

if ($Deep) {
    Section "Run Task 1 twice (needs DataNest running, or a warm cache)"
    $a = "outputs\_check_a"
    $b = "outputs\_check_b"
    try {
        python -m gtm task1 --out $a | Out-Null
        $ok1 = ($LASTEXITCODE -eq 0)
        python -m gtm task1 --out $b | Out-Null
        $ok2 = ($LASTEXITCODE -eq 0)
        if (-not ($ok1 -and $ok2)) {
            Bad "task1 failed (is DataNest running? uvicorn enrichment_api.app:app --port 8000)"
        } else {
            $diff = @()
            foreach ($f in (Get-ChildItem $a -File | Where-Object { @("run.log", "run_summary.json") -notcontains $_.Name })) {
                $h1 = (Get-FileHash $f.FullName).Hash
                $h2 = (Get-FileHash (Join-Path $b $f.Name)).Hash
                if ($h1 -ne $h2) { $diff += $f.Name }
            }
            Check ($diff.Count -eq 0) "two runs give byte-identical files" "files differ between runs: $($diff -join ', ')"
            $calls = (Get-Content (Join-Path $b "run_summary.json") -Raw | ConvertFrom-Json).api.calls
            Check ($calls -eq 0) "second run made 0 API calls" "second run made $calls API calls"
        }
    } finally {
        Remove-Item $a, $b -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ""
if ($script:fails -eq 0) {
    Write-Host "ALL GOOD ($($script:warns) warning(s))" -ForegroundColor Green
} else {
    Write-Host "$($script:fails) CHECK(S) FAILED" -ForegroundColor Red
    exit 1
}
