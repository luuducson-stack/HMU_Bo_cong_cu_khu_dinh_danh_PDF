"""Windows OCR backend: runs Windows.Media.Ocr.OcrEngine through PowerShell on a batch of page tiles."""

import json
import math
import queue
import struct
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

_PS_OCR_SCRIPT = r"""
param(
    [Parameter(Mandatory=$true)][string]$ManifestPath,
    [Parameter(Mandatory=$true)][string]$OutputPath
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $lang = New-Object Windows.Globalization.Language('en-US')
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}
if ($null -eq $engine) { throw 'No Windows OCR engine/language is installed' }

$raw = Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$items = if ($raw -is [System.Array]) { $raw } else { @($raw) }
$out = @{}

foreach ($item in $items) {
    if ($null -eq $item) { continue }
    $pno = [string]$item.page
    $imgPath = [string]$item.path
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    if ($bitmap.PixelWidth -gt [Windows.Media.Ocr.OcrEngine]::MaxImageDimension -or $bitmap.PixelHeight -gt [Windows.Media.Ocr.OcrEngine]::MaxImageDimension) { throw 'OCR tile exceeds Windows OCR maximum image dimension' }
    $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $words = New-Object System.Collections.Generic.List[object]
    foreach ($line in $res.Lines) {
        foreach ($w in $line.Words) {
            $r = $w.BoundingRect
            $words.Add(@{
                t = $w.Text
                x = [double]$r.X
                y = [double]$r.Y
                w = [double]$r.Width
                h = [double]$r.Height
            })
        }
    }
    # Word rects are in the frame deskewed by TextAngle (degrees, null without text); run_batch maps them back.
    $angle = if ($null -eq $res.TextAngle) { 0.0 } else { [double]$res.TextAngle }
    $out[[string]$item.key] = @{ angle = $angle; words = $words }
    $stream.Dispose()
    $bitmap.Dispose()
    [Console]::Out.WriteLine("PAGE_DONE:$pno")
    [Console]::Out.Flush()
}

$json = $out | ConvertTo-Json -Depth 6 -Compress
[System.IO.File]::WriteAllText($OutputPath, $json, [System.Text.Encoding]::UTF8)
"""


def recognizer_language() -> str:
    """Language tag and maximum image size of the Windows OCR engine; 'OCR_UNAVAILABLE' when PowerShell cannot say."""
    query = """Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language('en-US')))}
if ($null -eq $engine) {throw 'OCR unavailable'}
[Console]::WriteLine($engine.RecognizerLanguage.LanguageTag)
[Console]::WriteLine([Windows.Media.Ocr.OcrEngine]::MaxImageDimension)
"""
    try:
        result = subprocess.run(
            ['powershell', '-NoProfile', '-Command', query], capture_output=True, text=True, timeout=15, check=True
        )
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 'OCR_UNAVAILABLE'


def _unrotate(words, angle, width, height):
    """Windows OCR returns word rects as if the image were deskewed by `angle` degrees around its centre; map them back.

    Each rect becomes the axis-aligned box of its 4 rotated corners (a little larger than the word: the safe side for masks).
    """
    if not angle:
        return words
    sin, cos = math.sin(math.radians(angle)), math.cos(math.radians(angle))
    cx, cy = width / 2, height / 2
    out = []
    for word in words:
        corners = [(word['x'] + dx * word['w'], word['y'] + dy * word['h']) for dx in (0, 1) for dy in (0, 1)]
        xs = [cx + (x - cx) * cos - (y - cy) * sin for x, y in corners]
        ys = [cy + (x - cx) * sin + (y - cy) * cos for x, y in corners]
        out.append({**word, 'x': min(xs), 'y': min(ys), 'w': max(xs) - min(xs), 'h': max(ys) - min(ys)})
    return out


def _png_size(path):
    with open(path, 'rb') as png:
        return struct.unpack('>II', png.read(24)[16:24])  # IHDR: width, height


def _read_ocr_process(proc, timeout, on_line):
    events = queue.Queue()
    errors = []

    def stdout():
        try:
            for line in proc.stdout:
                events.put(line)
        finally:
            events.put(None)

    def stderr():
        errors.extend(proc.stderr.readlines())

    readers = [threading.Thread(target=stdout, daemon=True), threading.Thread(target=stderr, daemon=True)]
    for reader in readers:
        reader.start()
    deadline = time.monotonic() + timeout
    try:
        while True:
            line = events.get(timeout=max(0.001, deadline - time.monotonic()))
            if line is None:
                break
            on_line(line.strip())
        proc.wait(timeout=max(0.001, deadline - time.monotonic()))
    except (queue.Empty, subprocess.TimeoutExpired):
        proc.kill()
        proc.wait()
        raise RuntimeError(f'OCR batch exceeded {timeout}s')
    except Exception:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        raise
    finally:
        for reader in readers:
            reader.join(timeout=5)
    return ''.join(errors)


def run_batch(
    items: list[dict], work_dir: Path, index: int, timeout: float, on_page_done: Callable[[int], None]
) -> dict[str, list[dict]]:
    """OCR one batch of tiles (`{'page', 'key', 'x', 'y', 'path'}`) in one PowerShell process; words by tile key.

    `on_page_done(page)` runs for each tile as soon as the process reports it, before the process exits.
    """
    script_path = work_dir / f"run_ocr_{index}.ps1"
    m_path = work_dir / f"manifest_{index}.json"
    o_path = work_dir / f"ocr_out_{index}.json"
    script_path.write_text(_PS_OCR_SCRIPT, encoding="utf-8")
    m_path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    pages = {item['page'] for item in items}
    with subprocess.Popen(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
            "-ManifestPath",
            str(m_path),
            "-OutputPath",
            str(o_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    ) as proc:

        def live_progress(line):
            if not line.startswith('PAGE_DONE:'):
                return
            pno = int(line.split(':', 1)[1])
            if pno not in pages:
                raise RuntimeError('Unexpected OCR page')
            on_page_done(pno)

        stderr_txt = _read_ocr_process(proc, timeout, live_progress)
        ret = proc.returncode
    if ret != 0:
        raise RuntimeError(f"OCR PowerShell failed (exit {ret}): {stderr_txt.strip()}")
    result = json.loads(o_path.read_text(encoding="utf-8-sig"))
    if set(result) != {item['key'] for item in items}:
        raise RuntimeError('OCR returned incomplete page tiles')
    paths = {item['key']: item['path'] for item in items}
    return {key: _unrotate(tile['words'] or [], tile['angle'], *_png_size(paths[key])) for key, tile in result.items()}
