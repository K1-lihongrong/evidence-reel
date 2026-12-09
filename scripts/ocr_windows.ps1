# ocr_windows.ps1 - Windows 内置 OCR 适配器（零安装，无需 Python 依赖）
# 契约同 scripts/ocr_rapidocr.py：接收 N 个图片路径，每个图输出一行 JSON。
# 必须用 powershell.exe 5.1 运行（pwsh 7 加载不了 WinRT 类型）。
# 注意：WinRT 类型先装进变量再用，别在后面的语句里直接写类型字面量 ——
# -File 模式下类型字面量按解析期解析，而 WinRT 类型要到运行期才注册。
param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Paths)
$ErrorActionPreference = 'Stop'
# 管道默认按控制台代码页输出，中文会乱码；钉成 UTF-8 与调用方的解码一致
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null
$AsTaskExt = [System.WindowsRuntimeSystemExtensions]
$OcrEngine = [Windows.Media.Ocr.OcrEngine, Windows.Media, ContentType=WindowsRuntime]
$Language = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$StorageFile = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$FileAccessMode = [Windows.Storage.FileAccessMode, Windows.Storage, ContentType=WindowsRuntime]
$BitmapDecoder = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$SoftwareBitmap = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$OcrResult = [Windows.Media.Ocr.OcrResult, Windows.Media, ContentType=WindowsRuntime]
$asTask = ($AsTaskExt.GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  $task.Wait(-1) | Out-Null
  $task.Result
}
$engine = $null
try { $engine = $OcrEngine::TryCreateFromLanguage((New-Object $Language 'zh-Hans-CN')) } catch { }
if (-not $engine) { $engine = $OcrEngine::TryCreateFromUserProfileLanguages() }
if (-not $engine) { [Console]::Error.WriteLine('no windows ocr language pack'); exit 2 }
foreach ($p in $Paths) {
  if (-not $p -or $p.StartsWith('-')) { continue }
  $sw = [Diagnostics.Stopwatch]::StartNew()
  $stream = $null
  try {
    $full = (Resolve-Path -LiteralPath $p).ProviderPath
    $file = Await ($StorageFile::GetFileFromPathAsync($full)) $StorageFile
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime])
    $decoder = Await ($BitmapDecoder::CreateAsync($stream)) $BitmapDecoder
    $bmp = Await ($decoder.GetSoftwareBitmapAsync()) $SoftwareBitmap
    $res = Await ($engine.RecognizeAsync($bmp)) $OcrResult
    $blocks = @()
    foreach ($line in $res.Lines) {
      $words = @($line.Words)
      if ($words.Count -eq 0) { continue }
      $x = ($words | ForEach-Object { $_.BoundingRect.X } | Measure-Object -Minimum).Minimum
      $y = ($words | ForEach-Object { $_.BoundingRect.Y } | Measure-Object -Minimum).Minimum
      $blocks += [pscustomobject]@{ text = $line.Text; score = 1.0; box = @(@([int]$x,[int]$y)) }
    }
    $out = [pscustomobject]@{ img = $p; blocks = $blocks; ms = [int]$sw.ElapsedMilliseconds }
  } catch {
    $out = [pscustomobject]@{ img = $p; blocks = @(); error = "$($_.Exception.Message)"; ms = [int]$sw.ElapsedMilliseconds }
  } finally {
    if ($stream) { $stream.Dispose() }
  }
  Write-Output ($out | ConvertTo-Json -Compress -Depth 6)
}
