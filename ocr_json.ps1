param(
    [Parameter(Mandatory=$true)][string]$PathFile,
    [string]$Language = 'zh-Hant-HK'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.FileAccessMode, Windows.Foundation, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$engine = $null
$tried = @()
# Only Chinese script variants may fall back to each other. Never use a
# different language as a silent fallback: Chinese OCR reading Japanese is
# exactly what produced wrong star-bond values.
$fallbacks = switch -Regex ($Language) {
    '^zh-Hant' { @('zh-Hant-HK', 'zh-Hant-TW') }
    '^zh-Hans' { @('zh-Hans-CN') }
    default { @() }
}
foreach ($candidate in @($Language) + $fallbacks) {
    if ([string]::IsNullOrWhiteSpace($candidate) -or $tried -contains $candidate) { continue }
    $tried += $candidate
    try {
        $lang = [Windows.Globalization.Language]::new($candidate)
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
    } catch {
        $engine = $null
    }
    if ($null -ne $engine) {
        if ($candidate -ne $Language) {
            [Console]::Error.WriteLine("OCR fallback: $candidate")
        }
        break
    }
}
if ($null -eq $engine) {
    throw "No OCR engine for $Language. Install the Windows OCR language pack for this language. Tried: $($tried -join ', ')"
}

$paths = Get-Content -LiteralPath $PathFile -Raw -Encoding UTF8 | ConvertFrom-Json
$all = @()
foreach ($path in @($paths)) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync([string]$path)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

    $lines = @()
    foreach ($line in $result.Lines) {
        $words = @()
        foreach ($word in $line.Words) {
            $r = $word.BoundingRect
            $words += [PSCustomObject]@{ text = $word.Text; x = [double]$r.X; y = [double]$r.Y; w = [double]$r.Width; h = [double]$r.Height }
        }
        $lines += [PSCustomObject]@{ text = $line.Text; words = $words }
    }
    $all += [PSCustomObject]@{ file = [System.IO.Path]::GetFileName([string]$path); lines = $lines }
    $stream.Dispose()
}
$all | ConvertTo-Json -Depth 8 -Compress
