# Turns pictures, PDFs and old Word files into text and preview pictures, using only what Windows already has.
# Nothing leaves the computer. Called by reader.py:  read.ps1 jobs.json results.jsonl
param([string]$Jobs, [string]$Results)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
[void][Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapEncoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
[void][Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]

$methods = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$asOperation = $methods | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$asAction = $methods | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function Wait-Result($operation, [type]$type) { $asOperation.MakeGenericMethod($type).Invoke($null, @($operation)).GetAwaiter().GetResult() }
function Wait-Action($action) { [void]$asAction.Invoke($null, @($action)).GetAwaiter().GetResult() }

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages[0]) }

function Read-Picture($stream, [string]$preview, [switch]$turns) {
    $decoder = Wait-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $transform = New-Object Windows.Graphics.Imaging.BitmapTransform
    # Small pictures such as screenshots are enlarged: the text reader misses letters under about 20 dots high.
    $longest = [math]::Max($decoder.PixelWidth, $decoder.PixelHeight)
    $scale = [math]::Min(2600 / $longest, $(if ($longest -lt 1800) { 3 } else { 1 }))
    $transform.ScaledWidth = [uint32][math]::Max(1, $decoder.PixelWidth * $scale)
    $transform.ScaledHeight = [uint32][math]::Max(1, $decoder.PixelHeight * $scale)
    $transform.InterpolationMode = 'Fant'
    $bitmap = Wait-Result ($decoder.GetSoftwareBitmapAsync('Bgra8', 'Premultiplied', $transform, 'RespectExifOrientation', 'ColorManageToSRgb')) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $seen = Wait-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $memory = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $encoder = Wait-Result ([Windows.Graphics.Imaging.BitmapEncoder]::CreateAsync([Windows.Graphics.Imaging.BitmapEncoder]::JpegEncoderId, $memory)) ([Windows.Graphics.Imaging.BitmapEncoder])
    $encoder.SetSoftwareBitmap($bitmap)
    Wait-Action ($encoder.FlushAsync())
    $memory.Seek(0)
    $net = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($memory)
    $file = [IO.File]::Create($preview)
    try { $net.CopyTo($file) } finally { $file.Close(); $net.Dispose(); $bitmap.Dispose() }
    $words = @(foreach ($line in $seen.Lines) { foreach ($w in $line.Words) {
        $box = $w.BoundingRect
        , @($w.Text, [int]$box.X, [int]$box.Y, [int]$box.Width, [int]$box.Height)
    } })
    # Little was read: the picture may be sideways, or a map with writing in every direction.
    $turned = @(if ($turns -and $words.Count -lt 120) { foreach ($way in 'Clockwise90Degrees', 'Clockwise180Degrees', 'Clockwise270Degrees') {
        $transform.Rotation = $way
        $other = Wait-Result ($decoder.GetSoftwareBitmapAsync('Bgra8', 'Premultiplied', $transform, 'RespectExifOrientation', 'ColorManageToSRgb')) ([Windows.Graphics.Imaging.SoftwareBitmap])
        try { @((Wait-Result ($engine.RecognizeAsync($other)) ([Windows.Media.Ocr.OcrResult])).Lines | ForEach-Object { $_.Text }) -join "`n" } finally { $other.Dispose() }
    } })
    @{ turned = $turned; image = [IO.Path]::GetFileName($preview); text = (@($seen.Lines | ForEach-Object { $_.Text }) -join "`n"); words = $words }
}

function Open-File([string]$path) { Wait-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile]) }

$word = $null
$utf8 = New-Object Text.UTF8Encoding($false)
try {
    foreach ($job in @([IO.File]::ReadAllText($Jobs) | ConvertFrom-Json | ForEach-Object { $_ })) {
        $out = @{ id = $job.id; pages = @() }
        try {
            if ($job.type -eq 'image') {
                $stream = Wait-Result ((Open-File $job.path).OpenAsync('Read')) ([Windows.Storage.Streams.IRandomAccessStream])
                try { $out.pages = @(Read-Picture $stream "$($job.preview)-1.jpg" -turns) } finally { $stream.Dispose() }
            }
            elseif ($job.type -eq 'pdf') {
                $pdf = Wait-Result ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync((Open-File $job.path))) ([Windows.Data.Pdf.PdfDocument])
                $out.pages = @(for ($i = 0; $i -lt $pdf.PageCount; $i++) {
                    $page = $pdf.GetPage($i)
                    $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
                    $options = New-Object Windows.Data.Pdf.PdfPageRenderOptions
                    if ($page.Size.Width -ge $page.Size.Height) { $options.DestinationWidth = 2400 } else { $options.DestinationHeight = 2400 }
                    Wait-Action ($page.RenderToStreamAsync($stream, $options))
                    Read-Picture $stream "$($job.preview)-$($i + 1).jpg"
                    $page.Dispose(); $stream.Dispose()
                })
            }
            elseif ($job.type -eq 'word') {
                if (-not $word) {
                    $word = New-Object -ComObject Word.Application
                    $word.Visible = $false; $word.DisplayAlerts = 0
                    $word.AutomationSecurity = 3  # never run macros
                }
                $doc = $word.Documents.Open($job.path, $false, $true, $false, 'no-password')
                try { $out.text = $doc.Content.Text -replace "`r", "`n" } finally { $doc.Close([ref]$false) }
            }
        }
        catch {
            $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }
            $out = @{ id = $job.id; error = $e.Message.Trim() }
        }
        [IO.File]::AppendAllText($Results, (ConvertTo-Json $out -Depth 6 -Compress) + "`n", $utf8)
    }
}
finally { if ($word) { $word.Quit([ref]$false) } }
