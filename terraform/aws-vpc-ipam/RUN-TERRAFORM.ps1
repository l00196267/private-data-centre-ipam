# RUN-TERRAFORM.ps1 - staged, evidence-capturing Terraform workflow for the AWS VPC IPAM PoC.
#   -Stage plan     : fmt/init/validate/plan, saves plan + logs (no AWS changes)
#   -Stage apply    : applies the saved plan after typing YES, captures outputs
#   -Stage evidence : read-only - outputs, state list, hybrid reconciliation
#   -Stage destroy  : after typing YES - removes ONLY resources in this Terraform state
# Credentials: your existing AWS CLI login. Nothing secret is written to the logs.
# Stage 18G: credential-free checks are fmt / validate / `terraform test` (mocked provider). -Stage plan/apply contact AWS
# and belong to Stage 18H; apply is NOT authorised before the 18H review. The CIDR comes from ../intent/hybrid-ipam-intent.json.
# Stage 18H-A: real saved plan validated. Stage 18H-B: applied from the saved plan 18h-b-preapply.tfplan (git-ignored).
# Credentials (18H-A): local credential_process profile outside the repository (see README); no access keys.
param([ValidateSet("plan","apply","evidence","destroy")][string]$Stage = "plan",
      [string]$AwsProfile = "ipam-terraform-process")

$ErrorActionPreference = "Stop"
$Here    = Split-Path -Parent $MyInvocation.MyCommand.Path
$Project = Split-Path -Parent (Split-Path -Parent $Here)
$Logs    = Join-Path $Project "08-evidence\logs"
$Python  = Join-Path $Project ".venv\Scripts\python.exe"
$Stamp   = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$env:TF_IN_AUTOMATION = "1"

function Run([string]$Name, [string[]]$TfArgs) {
    $log = Join-Path $Logs "terraform-$Name-$Stamp.txt"
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $out = & terraform @TfArgs -no-color 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE; $ErrorActionPreference = $prev
    $out | ForEach-Object { Write-Host $_ }
    [System.IO.File]::WriteAllLines($log, $out, (New-Object System.Text.UTF8Encoding($false)))
    if ($code -ne 0) { throw "terraform $Name failed (exit $code). Log: $log" }
}

if (-not (Get-Command terraform -ErrorAction SilentlyContinue)) {
    throw "terraform not found on PATH. Install: winget install Hashicorp.Terraform"
}
Push-Location $Here
try {
    switch ($Stage) {
        "plan" {
            Run "version"  @("version")
            & terraform fmt -check -recursive | Out-Null
            Run "init"     @("init", "-input=false")
            Run "validate" @("validate")
            Run "plan"     @("plan", "-input=false", "-var-file=example.tfvars", "-var=aws_profile=$AwsProfile", "-out=18h-a.tfplan")
            Write-Host "`nReview the plan above. Next: .\RUN-TERRAFORM.ps1 -Stage apply"
        }
        "apply" {
            if (-not (Test-Path "18h-a.tfplan")) { throw "Run -Stage plan first." }
            $a = Read-Host "Stage 18H-B only, after review. Apply creates: 1 VPC IPAM (Advanced tier), 2 pools, 2 pool CIDRs, 0 VPCs (default). Type YES"
            if ($a -ne "YES") { Write-Host "Not applied."; return }
            Run "apply"  @("apply", "-input=false", "18h-a.tfplan")
            Run "output" @("output", "-json")
        }
        "evidence" {
            Run "output"     @("output", "-json")
            Run "state-list" @("state", "list")
            & $Python (Join-Path $Project "05-automation\78-stage18i-hybrid-reconcile.py") live --profile $AwsProfile
        }
        "destroy" {
            $a = Read-Host "Destroy ONLY the resources in this Terraform state (IPAM PoC). Evidence first! Type YES"
            if ($a -ne "YES") { Write-Host "Not destroyed."; return }
            Run "destroy" @("destroy", "-input=false", "-auto-approve")
        }
    }
} finally { Pop-Location }
