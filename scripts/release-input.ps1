# Keep release timestamps as supplied: both their offset (freshness checks)
# and their exact fractional precision (evidence copied to downstream reports).
function Read-ReleaseInputJson {
  param([Parameter(Mandatory = $true)][string]$Path)

  $raw = Get-Content -Raw -LiteralPath $Path -Encoding UTF8
  if ((Get-Command ConvertFrom-Json).Parameters.ContainsKey("DateKind")) {
    return ConvertFrom-Json -InputObject $raw -DateKind String
  }

  # Windows PowerShell leaves ISO strings alone. PowerShell 7.0-7.4 can
  # coerce them to DateTime. Recover only those top-level strings, not a
  # re-serialized date, and leave the rest of the evidence untouched.
  $payload = ConvertFrom-Json -InputObject $raw
  $document = $null
  try {
    foreach ($name in @("generated_at", "checked_at")) {
      $field = $payload.PSObject.Properties[$name]
      if ($field.Value -is [datetime] -or $field.Value -is [datetimeoffset]) {
        if ($null -eq $document) {
          $document = [System.Text.Json.JsonDocument]::Parse($raw)
        }
        $field.Value = $document.RootElement.GetProperty($field.Name).GetString()
      }
    }
    return $payload
  } finally {
    if ($null -ne $document) {
      $document.Dispose()
    }
  }
}
