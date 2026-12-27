param([Parameter(Mandatory=$true)][string]$Job, [switch]$CompileOnly, [switch]$Server, [switch]$Check)
$ErrorActionPreference = 'Stop'
$root = 'C:\Program Files\Ansys Zemax OpticStudio 2023 R1.00'
[void][Reflection.Assembly]::LoadFrom("$root\ZOSAPI_NetHelper.dll")
if (![ZOSAPI_NetHelper.ZOSAPI_Initializer]::Initialize($root)) {throw 'ZOS-API initialization failed'}
$libs = @("$root\ZOSAPI_Interfaces.dll","$root\ZOSAPI.dll")
foreach ($dll in $libs) { [void][Reflection.Assembly]::LoadFrom($dll) }
Add-Type -ReferencedAssemblies ($libs + @('System.Web.Extensions','System.Core')) -Path (Join-Path $PSScriptRoot 'Worker.cs')
if ($CompileOnly) {return}
if ((Get-Service -Name 'ANSYS, Inc. License Manager').Status -ne 'Running') {
    if (!$Server -and !$Check) {throw 'Open ANSYS License Management Center and click Start first.'}
    try {
        Start-Service -Name 'ANSYS, Inc. License Manager'
        (Get-Service -Name 'ANSYS, Inc. License Manager').WaitForStatus('Running',[TimeSpan]::FromSeconds(25))
    } catch {throw 'Open ANSYS License Management Center and click Start first.'}
}
if ($Check) {return}
if ($Server) {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    [LensWorker]::Serve((Resolve-Path -LiteralPath $Job).Path)
    return
}
[LensWorker]::Run((Resolve-Path -LiteralPath $Job).Path)
