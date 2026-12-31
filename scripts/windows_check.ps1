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
$dashboard = $null

function Invoke-Module([int]$Expect, [string]$Module, [string[]]$Arguments) {
    $text = & $Python -m "poi_node.$Module" --state $state @Arguments | Out-String
    if ($LASTEXITCODE -ne $Expect) { throw "$Module $($Arguments[0]) returned exit code $LASTEXITCODE instead of $Expect. $text" }
    if ($text.Trim()) { $text | ConvertFrom-Json }
}
function Poi { Invoke-Module 0 'governance_cli' $args }
function Memory { Invoke-Module 0 'memory_cli' $args }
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
    Step 'Observer reports a changed value' {
        $null = Memory --namespace genesis remember topic 'measured value is 43'
        Assert (@((Memory observe).findings | Where-Object { $_.kind -eq 'differs' }).Count -eq 1) 'the difference was not reported'
    }
    Step 'Serve memory to an AI tool over MCP' {
        $request = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}', '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'
        $replies = @($request | & $Python -m poi_node.memory_cli --state $state serve | ForEach-Object { $_ | ConvertFrom-Json })
        Assert ($replies.Count -eq 2 -and $replies[1].result.tools.Count -eq 7) 'the MCP server did not list its 7 tools'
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
        $script:dashboard = Start-Process $Python -PassThru -NoNewWindow -RedirectStandardOutput "$dir/dashboard.txt" -RedirectStandardError "$dir/dashboard-errors.txt" `
            -ArgumentList '-m', 'poi_node.dashboard_http', '--port', '0', '--state', "`"$state`"", '--web', "`"$web`""
        $link = $null
        for ($try = 0; $try -lt 100 -and -not $link; $try++) {
            Start-Sleep -Milliseconds 200
            $link = Select-String -Path "$dir/dashboard.txt" -Pattern '(http://\S+)/#token=(\S+)'
        }
        Assert $link "it did not start. $(Get-Content "$dir/dashboard-errors.txt" -Raw)"
        $address, $token = $link.Matches[0].Groups[1, 2].Value
        Assert ((Invoke-WebRequest "$address/" -UseBasicParsing).StatusCode -eq 200) 'the page did not load'
        $data = Invoke-RestMethod "$address/api/v1/state" -Headers @{ Authorization = "Bearer $token" }
        Assert ($data.ledger.entries -ge 1) 'the dashboard returned no ledger data'
    }
}
finally {
    if ($dashboard -and -not $dashboard.HasExited) { $dashboard.Kill(); $dashboard.WaitForExit() }
    Pop-Location
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
}
if ($failed) { Write-Host "$failed step(s) failed." -ForegroundColor Red; exit 1 }
Write-Host 'Everything works on this computer.' -ForegroundColor Green
