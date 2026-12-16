# Phase 1 - check Ollama / LM Studio on Ferdinand's Windows PC (RX 5700 / Vulkan).
# Run on the Windows host only. A cloud VM cannot see this GPU.
# Keep this file ASCII-only (PowerShell 5.1 safe; no UTF-8 em-dash / smart quotes).
#
# Usage (from repo root):
#   powershell -ExecutionPolicy Bypass -File .\scripts\windows\check-local-inference.ps1
# Or via Python (same checks, cross-platform messaging):
#   python main.py check
#   jarvis check

$ErrorActionPreference = "Continue"
$OllamaHost = if ($env:OLLAMA_HOST) { $env:OLLAMA_HOST.TrimEnd("/") } else { "http://127.0.0.1:11434" }
$LmHost = if ($env:LMSTUDIO_HOST) { $env:LMSTUDIO_HOST.TrimEnd("/") } else { "http://127.0.0.1:1234/v1" }

Write-Host "=== Jarvis local inference check (Windows) ==="
Write-Host "Host: $env:COMPUTERNAME  OS: $([System.Environment]::OSVersion.VersionString)"
Write-Host "Target GPU (expected): AMD Radeon RX 5700 ~8GB - use Vulkan, not CUDA."
Write-Host ""

function Test-JsonGet([string]$Url) {
    try {
        $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
        return @{ Ok = $true; Status = [int]$resp.StatusCode; Body = $resp.Content }
    } catch {
        return @{ Ok = $false; Status = 0; Body = $_.Exception.Message }
    }
}

function Has-Qwen25-7b([object[]]$Names) {
    foreach ($n in $Names) {
        $s = [string]$n
        if ($s -match '(?i)qwen2\.5' -and $s -match '(?i)7b') { return $true }
        if ($s -match '(?i)qwen25' -and $s -match '(?i)7b') { return $true }
    }
    return $false
}

# --- Ollama ---
Write-Host "Ollama @ $OllamaHost"
$ver = Test-JsonGet "$OllamaHost/api/version"
if (-not $ver.Ok) {
    Write-Host "  FAIL: not reachable - $($ver.Body)"
    Write-Host "  Tip: install Ollama, enable Vulkan, run 'ollama serve', then 'ollama pull qwen2.5:7b'"
} else {
    Write-Host "  version body: $($ver.Body)"
    $tags = Test-JsonGet "$OllamaHost/api/tags"
    if (-not $tags.Ok) {
        Write-Host "  FAIL: /api/tags - $($tags.Body)"
    } else {
        try {
            $parsed = $tags.Body | ConvertFrom-Json
            $names = @()
            foreach ($m in @($parsed.models)) {
                if ($m.name) { $names += [string]$m.name }
                elseif ($m.model) { $names += [string]$m.model }
            }
            Write-Host "  models: $($names -join ', ')"
            if (Has-Qwen25-7b $names) {
                Write-Host "  OK: qwen2.5:7b-like model present"
            } else {
                Write-Host "  WARN: no qwen2.5:7b-like tag - run: ollama pull qwen2.5:7b"
            }
        } catch {
            Write-Host "  WARN: could not parse tags JSON - $($_.Exception.Message)"
        }
    }
}

Write-Host ""

# --- LM Studio ---
Write-Host "LM Studio @ $LmHost"
$models = Test-JsonGet "$LmHost/models"
if (-not $models.Ok) {
    Write-Host "  FAIL: not reachable - $($models.Body)"
    Write-Host "  Tip: open LM Studio, load Qwen2.5-7B Instruct Q4_K_M, start local server on port 1234, Vulkan GPU."
} else {
    try {
        $parsed = $models.Body | ConvertFrom-Json
        $names = @()
        foreach ($m in @($parsed.data)) {
            if ($m.id) { $names += [string]$m.id }
        }
        Write-Host "  models: $($names -join ', ')"
        if (Has-Qwen25-7b $names) {
            Write-Host "  OK: qwen2.5:7b-like model present"
        } else {
            Write-Host "  WARN: no qwen2.5:7b-like id loaded"
        }
    } catch {
        Write-Host "  WARN: could not parse models JSON - $($_.Exception.Message)"
        Write-Host "  raw: $($models.Body.Substring(0, [Math]::Min(200, $models.Body.Length)))"
    }
}

Write-Host ""
Write-Host "Vulkan / AMD notes (best-effort):"
Write-Host "  - Prefer Ollama Vulkan build or LM Studio Vulkan backend for RX 5700 (gfx1010)."
Write-Host "  - Dispatcher budget: Qwen2.5-7B Q4_K_M ~4.8 GB VRAM; avoid loading a second 7B at once."
$vulkan = Get-Command vulkaninfo -ErrorAction SilentlyContinue
if ($vulkan) {
    Write-Host "  - vulkaninfo found at $($vulkan.Source) - run: vulkaninfo --summary"
    try {
        $summary = & vulkaninfo --summary 2>&1 | Out-String
        if ($summary -match 'AMD|Radeon|5700') {
            Write-Host "  - vulkaninfo summary mentions AMD/Radeon (good)."
        } else {
            Write-Host "  - vulkaninfo ran; confirm AMD device in output."
        }
    } catch {
        Write-Host "  - vulkaninfo --summary failed: $($_.Exception.Message)"
    }
} else {
    Write-Host "  - vulkaninfo not on PATH. Install AMD drivers / Vulkan SDK if local inference fails."
}

Write-Host ""
Write-Host "Next: python main.py check   OR   jarvis check"
Write-Host "Chat:  python main.py chat `"hello`"   OR   jarvis brain `"hello`""
Write-Host "Done."
