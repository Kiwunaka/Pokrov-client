# Git's default output quotes and escapes some names, including non-ASCII
# filenames. Read its NUL-delimited output directly, not through PowerShell's
# line-oriented native command pipeline or the machine's console code page.
function Get-TrackedSourcePaths {
  param(
    [Parameter(Mandatory = $true)][string]$Root,
    [ValidatePattern('^([0-9a-f]{40}|[0-9a-f]{64})$')][string]$CommitSha
  )

  $info = [System.Diagnostics.ProcessStartInfo]::new()
  $info.FileName = "git"
  $info.WorkingDirectory = (Resolve-Path -LiteralPath $Root).ProviderPath
  $info.Arguments = if ($CommitSha) {
    "ls-tree -r -z --name-only $CommitSha"
  } else {
    "ls-files -z"
  }
  $info.UseShellExecute = $false
  $info.RedirectStandardOutput = $true
  $info.StandardOutputEncoding = [System.Text.UTF8Encoding]::new($false, $true)

  $process = [System.Diagnostics.Process]::Start($info)
  try {
    $paths = $process.StandardOutput.ReadToEnd()
    $process.WaitForExit()
    if ($process.ExitCode -ne 0 -or -not $paths -or $paths[-1] -ne [char]0) {
      throw "Git did not return a complete, non-empty list of tracked source paths."
    }
    return $paths.Split([char[]]@([char]0), [System.StringSplitOptions]::RemoveEmptyEntries)
  } finally {
    $process.Dispose()
  }
}

# The clean-clone and archive gates must apply the same source-only rules.
function Get-ForbiddenSourcePaths {
  param([Parameter(Mandatory = $true)][string[]]$Paths)

  $forbiddenPathPattern = '(^|/)(build|dist|out|artifacts|coverage|reports|logs|screenshots|screen-shots|tmp|\.tmp|\.dart_tool|\.gradle|ephemeral|node_modules|config/local|private-release-evidence|resources/runtime|[^/]+\.xcframework)(/|$)'
  $forbiddenExtensionPattern = '\.(dll|exe|aar|so|dylib|pfx|p12|keystore|jks|pem|key|mobileprovision|cer|crt|env|apk|aab|ipa|msi|msix|dmg|pkg|zip|tar\.gz|log)$'
  $localFilePattern = '(^|/)(local\.properties|\.env\..+)$'

  foreach ($path in $Paths) {
    $normalized = $path -replace '\\', '/'
    if ($normalized -match $forbiddenPathPattern -or
        $normalized -match $forbiddenExtensionPattern -or
        $normalized -match $localFilePattern) {
      $path
    }
  }
}
