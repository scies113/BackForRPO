param(
    [string]$PdfPath = "$PSScriptRoot\Отчет_КТ3_СИБ.pdf",
    [string]$OutDir = "$PSScriptRoot\preview_pages"
)

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
Remove-Item "$OutDir\*.png" -ErrorAction SilentlyContinue

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
$asTaskAction = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction'
})[0]

function AwaitOp($op, [type]$t) {
    $m = $asTaskGeneric.MakeGenericMethod($t)
    $task = $m.Invoke($null, @($op))
    $task.Wait() | Out-Null
    return $task.Result
}

function AwaitAct($act) {
    $task = $asTaskAction.Invoke($null, @($act))
    $task.Wait() | Out-Null
}

[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.StorageFolder, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime] | Out-Null

$pdfAbs = (Resolve-Path $PdfPath).Path
$outAbs = (Resolve-Path $OutDir).Path

$sf = AwaitOp ([Windows.Storage.StorageFile]::GetFileFromPathAsync($pdfAbs)) ([Windows.Storage.StorageFile])
$pdf = AwaitOp ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($sf)) ([Windows.Data.Pdf.PdfDocument])
$folder = AwaitOp ([Windows.Storage.StorageFolder]::GetFolderFromPathAsync($outAbs)) ([Windows.Storage.StorageFolder])

Write-Host "Rendering pages:" $pdf.PageCount
for ($i = 0; $i -lt $pdf.PageCount; $i++) {
    $page = $pdf.GetPage($i)
    $name = "page-{0:D2}.png" -f ($i + 1)
    $outFile = AwaitOp ($folder.CreateFileAsync($name, [Windows.Storage.CreationCollisionOption]::ReplaceExisting)) ([Windows.Storage.StorageFile])
    $stream = AwaitOp ($outFile.OpenAsync([Windows.Storage.FileAccessMode]::ReadWrite)) ([Windows.Storage.Streams.IRandomAccessStream])
    $opts = New-Object Windows.Data.Pdf.PdfPageRenderOptions
    $opts.DestinationWidth = [uint32]($page.Size.Width * 2)
    AwaitAct ($page.RenderToStreamAsync($stream, $opts))
    $stream.Dispose()
    $page.Dispose()
    Write-Host "Rendered $name"
}
