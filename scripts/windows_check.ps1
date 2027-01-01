# Runs the documented PoI workflow on this computer and reports each step.
# Uses only a new temporary folder, which it deletes afterwards. Your own PoI state is not touched.
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows_check.ps1
#
# Works in Windows PowerShell 5.1 and PowerShell 7.
param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
# A space and an accented letter, because Windows user folders often contain them.
$dir = Join-Path ([IO.Path]::GetTempPath()) ('poi check ' + [char]0xE9 + ' ' + [guid]::NewGuid().ToString('N').Substring(0, 8))
$state = Join-Path $dir 'state'
$failed = 0
$pages = @()

function Invoke-Module([int]$Expect, [string]$Module, [string[]]$Arguments) {
    $text = & $Python -m "poi_node.$Module" --state $state @Arguments | Out-String
    if ($LASTEXITCODE -ne $Expect) { throw "$Module $($Arguments[0]) returned exit code $LASTEXITCODE instead of $Expect. $text" }
    if ($text.Trim()) { $text | ConvertFrom-Json }
}
function Poi { Invoke-Module 0 'governance_cli' $args }
function Memory { Invoke-Module 0 'memory_cli' $args }
function Dev { Invoke-Module 0 'dev' $args }
function Assert($Condition, [string]$Message) { if (-not $Condition) { throw $Message } }
function Step([string]$Name, [scriptblock]$Body) {
    try { . $Body; Write-Host "PASS  $Name" -ForegroundColor Green }
    catch { $script:failed++; Write-Host "FAIL  $Name`n      $_" -ForegroundColor Red }
}
function Submit-Change([string]$Request) {
    foreach ($id in 'eval-a', 'eval-b') { $null = Poi attest --request $Request --id $id --key "$dir/$id.pem" --out "$Request.$id" }
    $null = Poi approve --request $Request --id owner --key "$dir/owner.pem" --out "$Request.approval"
    Poi apply --request $Request --approval "$Request.approval" --attestation "$Request.eval-a" --attestation "$Request.eval-b"
}

# Starts a local page and returns its address and access token.
function Start-Page([string]$Module, [string[]]$Arguments) {
    $page = Start-Process $Python -PassThru -NoNewWindow -RedirectStandardOutput "$dir/$Module.txt" -RedirectStandardError "$dir/$Module-errors.txt" `
        -ArgumentList (@('-m', "poi_node.$Module", '--port', '0', '--state', "`"$state`"") + $Arguments)
    $script:pages += $page
    $link = $null
    for ($try = 0; $try -lt 100 -and -not $link; $try++) {
        Start-Sleep -Milliseconds 200
        $link = Select-String -Path "$dir/$Module.txt" -Pattern '(http://\S+)/#token=(\S+)'
    }
    Assert $link "it did not start. $(Get-Content "$dir/$Module-errors.txt" -Raw)"
    $link.Matches[0].Groups[1, 2].Value
}

Push-Location $repo
try {
    $null = New-Item -ItemType Directory $dir
    Write-Host "PowerShell $($PSVersionTable.PSVersion), $(& $Python --version)"

    Step 'Create keys and enroll signers' {
        foreach ($id in 'owner', 'eval-a', 'eval-b') {
            $key = Poi keygen --key "$dir/$id.pem"
            $role = if ($id -eq 'owner') { 'owner' } else { 'evaluator' }
            $null = Poi enroll --id $id --label $id --role $role --public-key $key.public_key
        }
    }
    Step 'Sign and store a claim' {
        Set-Content -Path "$dir/results.json" -Value 'measured: 42'
        $script:evidence = (Poi preserve --file "$dir/results.json").sha256
        $working = Poi observe --namespace genesis --session s1 --subject topic --content 'measured value is 42'
        $null = Poi request --working-id $working.working_id --evidence $evidence --out "$dir/request.json"
        $null = Submit-Change "$dir/request.json"
        Assert ((Poi audit).ok) 'the audit failed'
    }
    Step 'Sign a checkpoint and check it' {
        $null = Poi checkpoint --id eval-a --key "$dir/eval-a.pem" --node genesis --out "$dir/checkpoint.json"
        Assert ((Poi check --file "$dir/checkpoint.json").ok) 'the checkpoint was refused'
    }
    Step 'Save, search and message through the memory service' {
        $null = Memory remember 'database choice' 'We chose PostgreSQL 16'
        $hit = (Memory search 'which database').results[0]
        Assert ($hit.trust -eq 'unverified' -and $hit.text -eq 'We chose PostgreSQL 16') 'the note was not found'
        $claim = (Memory --namespace genesis search 'measured value').results[0]
        Assert ($claim.trust -eq 'signed') 'the signed claim was not found'
        $null = Memory --agent one send two 'hello'
        Assert ((Memory --agent two inbox).messages[0].text -eq 'hello') 'the message did not arrive'
    }
    Step 'Load the knowledge libraries' {
        $null = Memory --namespace quantum learn quantum
        $hit = (Memory --namespace quantum search 'neglecton').results[0]
        $null = Memory --namespace security learn security
        Assert ((Memory --namespace security search 'Nomad bridge').results[0].text -match 'zero') 'the security entry was not found'
        Assert ($hit.text -match 'PROPOSED|No experiment') 'the library entry was not found'
    }
    Step 'Check code in one intent, and refuse invented names' {
        $code = "import sys`ntext, word = sys.argv[1:]`nprint(text.lower().split().count(word.lower()))"
        Set-Content -Path "$dir/good.py" -Value $code
        Set-Content -Path "$dir/bad.py" -Value "import json`njson.parse('1')"
        $report = Invoke-Module 0 'dev' @('verify', "$dir/good.py", '--intent', 'examples/word_count.intent.toml', '--run-tests', '--no-scanners')
        Assert ($report.verdict -eq 'passed' -and $report.tests.passed -eq 3) 'the correct program was not accepted'
        $report = Invoke-Module 1 'dev' @('verify', "$dir/bad.py")
        Assert ($report.verdict -eq 'failed') 'the invented name was not found'
    }
    $tools = & $Python -m poi_node.dev --state $state languages | Out-String | ConvertFrom-Json
    foreach ($case in @(
        @('ruby', 'rb', "require 'json'`nputs JSON.generate([1])", "require 'json'`nJSON.prase('1')"),
        @('rails', 'rb', "class Post < ApplicationRecord`n  has_many :comments`nend", "class Post < ApplicationRecord`n  has_lots :comments`nend"),
        @('django', 'py', "from django.db import models`nclass Post(models.Model):`n    title = models.CharField(max_length=9)", "from django.db import models`nclass Post(models.Model):`n    title = models.CharFeild(max_length=9)"))) {
        $language, $extension, $right, $wrong = $case
        if (-not $tools.$language.installed) { Write-Host "SKIP  Check $language code: $language is not installed"; continue }
        Step "Check $language code against the installed version" {
            Set-Content -Path "$dir/right.$extension" -Value $right
            Set-Content -Path "$dir/wrong.$extension" -Value $wrong
            $null = Invoke-Module 0 'dev' @('verify', "$dir/right.$extension", '--language', $language, '--no-scanners')
            $null = Invoke-Module 1 'dev' @('verify', "$dir/wrong.$extension", '--language', $language, '--no-scanners')
        }
    }
    Step 'Share a lesson with another computer' {
        $null = Invoke-Module 0 'dev' @('lesson', 'close files', 'Use a with block.', '--language', 'python')
        $desk = Invoke-Module 0 'share' @('keygen', '--key', "$dir/desk.key")
        $lab = Invoke-Module 0 'share' @('keygen', '--key', "$dir/lab.key")
        $null = Invoke-Module 0 'share' @('add', 'lab', $lab.card)
        $null = Invoke-Module 0 'share' @('send', 'lab', '--key', "$dir/desk.key", '--folder', "$dir/drive", '--lessons')
        $here, $state = $state, "$dir/lab"
        $null = Invoke-Module 0 'share' @('add', 'desk', $desk.card)
        $got = Invoke-Module 0 'share' @('receive', "$dir/drive", '--key', "$dir/lab.key")
        $state = $here
        Assert ($got.saved[0].trust -eq 'unverified' -and @($got.saved[0].new).Count -eq 1) 'the lesson did not arrive'
    }
    Step 'Check the health and hardware of this computer (no model)' {
        $report = & $Python -m poi_node.dev --state $state health | Out-String | ConvertFrom-Json
        Assert (@($report.checks | Where-Object { $_.check -eq 'databases' -and $_.state -eq 'ok' }).Count -eq 1) 'the databases were not healthy'
        $found = & $Python -c "import json; from poi_node.hardware import detect; print(json.dumps(detect()))" | ConvertFrom-Json
        Assert ($found.threads -ge 1 -and $found.memory_gb -gt $found.free_memory_gb -and $found.processor) 'the hardware was not recognised'
        Write-Host "      $($found.processor), $($found.cores) cores, $($found.threads) threads, $($found.memory_gb) GB, graphics: $($found.graphics -join ', ')"
    }
    $ready = @((& $Python -m poi_node.simulate status | Out-String | ConvertFrom-Json).ready)
    if ($ready -contains 'qudit') {
        $experiments = @($ready | Where-Object { $_ -ne 'circuit' })  # circuit needs a file
        Step "Simulate and check ($($experiments -join ', '))" {
            foreach ($experiment in $experiments) {
                $report = & $Python -m poi_node.simulate --state $state run $experiment | Out-String | ConvertFrom-Json
                Assert ($report.verdict -eq 'agrees') "$experiment did not agree with its checks"
            }
        }
    } else { Write-Host 'SKIP  Simulations: the simulation extra is not installed (see SIMULATION.md)' }
    Step 'Observer reports a changed value' {
        $null = Memory --namespace genesis remember topic 'measured value is 43'
        Assert (@((Memory observe).findings | Where-Object { $_.kind -eq 'differs' }).Count -eq 1) 'the difference was not reported'
    }
    Step 'Serve memory to an AI tool over MCP' {
        $request = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}', '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'
        $replies = @($request | & $Python -m poi_node.memory_cli --state $state serve | ForEach-Object { $_ | ConvertFrom-Json })
        Assert ($replies.Count -eq 2 -and $replies[1].result.tools.Count -eq 17) 'the MCP server did not list its 17 tools'
    }
    Step 'Use the workshop, a starter and a project' {
        $ordered = Dev workshop run algorithm:task-order needs=test:build needs=build:plan
        Assert (($ordered.output -join ' ') -eq 'plan build test') 'the hosted algorithm gave a wrong order'
        $null = Dev workspace add site "$dir/site" --starter full-stack-python
        Push-Location "$dir/site"
        # unittest reports on the error stream, which stops Windows PowerShell 5.1 when it is redirected.
        try { $null = & $Python -c "import sys, unittest; unittest.main(None, argv=['', 'discover', '-s', 'tests'], testRunner=unittest.TextTestRunner(sys.stdout))"; $passed = $LASTEXITCODE -eq 0 } finally { Pop-Location }
        Assert $passed 'the tests of the starter failed'
        $board = Dev project new Shop --goal 'Sell tea' --workflow full-stack-app --workspace site
        Assert ($board.tasks.Count -eq 9 -and @($board.ready).Count -eq 1) 'the project did not start with its tasks'
        Assert ((Dev stack --setup).made.Count -eq 8) 'the agent stack was not set up'
    }
    Step 'Make a workstation, run its tests and fill documents' {
        $made = Dev station new shop "$dir/shop" --stack full-stack-python --goal 'Sell tea' --tools=+git
        Assert ((Test-Path "$dir/shop/AGENTS.md") -and @($made.project.ready).Count -eq 1) 'the workstation was not made with its plan'
        Assert ((Dev station run shop python-test).state -eq 'passed') 'the tests of the workstation failed'
        $null = Dev package facts delaware-c-corporation --out "$dir/facts.json"
        $filled = Dev package fill delaware-c-corporation "$dir/facts.json" --workspace shop --blanks --html
        Assert ((Test-Path "$dir/shop/documents/3-bylaws.html") -and $filled.blank.Count -gt 20) 'the documents were not written'
        $tax = Dev workshop run algorithm:delaware-franchise-tax authorized=10000000 par=0.0001 issued=8000000 assets=10000
        Assert ([double]$tax.output[0] -eq 85165 -and [double]$tax.output[1] -eq 400) 'the franchise tax is wrong'
    }
    Step 'Back up, verify and restore' {
        $null = Poi backup-keygen --key "$dir/backup.key"
        $backup = Poi backup --key "$dir/backup.key" --to "$dir/backups"
        Assert ((Poi backup-verify --key "$dir/backup.key" --file $backup.file).ok) 'the backup did not verify'
        $null = Poi restore --key "$dir/backup.key" --file $backup.file --to "$dir/restored"
        $script:state = "$dir/restored"
        Assert ((Poi audit).ok) 'the restored state failed its audit'
        Assert ((Poi check --file "$dir/checkpoint.json").ok) 'the restored state does not match the checkpoint'
    }
    $state = Join-Path $dir 'state'
    Step 'Serve the dashboard' {
        $web = Join-Path $repo 'polyglot/web/dist'
        if (-not (Test-Path "$web/index.html")) {  # not built: check the server with a placeholder page
            $web = "$dir/web"
            $null = New-Item -ItemType Directory $web
            Set-Content -Path "$web/index.html" -Value 'placeholder'
        }
        $address, $token = Start-Page 'dashboard_http' @('--web', "`"$web`"")
        Assert ((Invoke-WebRequest "$address/" -UseBasicParsing).StatusCode -eq 200) 'the page did not load'
        $data = Invoke-RestMethod "$address/api/v1/state" -Headers @{ Authorization = "Bearer $token" }
        Assert ($data.ledger.entries -ge 1) 'the dashboard returned no ledger data'
    }
    Step 'Create a persona and use the live page (no camera, microphone or model)' {
        $null = Memory personas --save 'Check Reviewer' --instructions 'Look for mistakes.'
        $address, $token = Start-Page 'live_http' @()
        Assert ((Invoke-WebRequest "$address/" -UseBasicParsing).StatusCode -eq 200) 'the page did not load'
        $headers = @{ Authorization = "Bearer $token" }
        $say = { param($Text) Invoke-RestMethod "$address/api/v1/command" -Method Post -Headers $headers -Body (@{ text = $Text } | ConvertTo-Json) }
        Assert ((& $say 'be my check reviewer').items[0].name -eq 'check-reviewer') 'the persona was not found'
        $null = & $say 'remember that the live page works'
        Assert ((& $say 'search for live page').items[0].trust -eq 'unverified') 'the note was not found'
        Assert ((& $say 'approve the request').action -eq 'refused') 'approval by command was not refused'
    }
}
finally {
    foreach ($page in $pages) { if (-not $page.HasExited) { $page.Kill(); $page.WaitForExit() } }
    Pop-Location
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
}
if ($failed) { Write-Host "$failed step(s) failed." -ForegroundColor Red; exit 1 }
Write-Host 'Everything works on this computer.' -ForegroundColor Green
