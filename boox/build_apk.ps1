# Builds LearningMD-Boox.apk with the Android SDK command-line tools (no Gradle).
# Needs: Android SDK (platform + build-tools) and a JDK, e.g. the one bundled
# with Android Studio. Output: boox\build\LearningMD-Boox.apk
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot

$sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
if (-not $env:JAVA_HOME) { $env:JAVA_HOME = 'C:\Program Files\Android\Android Studio\jbr' }
$javac = Join-Path $env:JAVA_HOME 'bin\javac.exe'
$keytool = Join-Path $env:JAVA_HOME 'bin\keytool.exe'

$bt = Get-ChildItem (Join-Path $sdk 'build-tools') -Directory |
    Sort-Object { [version]($_.Name -replace '[^0-9.].*$', '') } | Select-Object -Last 1
$plat = Get-ChildItem (Join-Path $sdk 'platforms') -Directory |
    Where-Object { $_.Name -match '^android-\d+$' } |
    Sort-Object { [int]($_.Name -replace 'android-', '') } | Select-Object -Last 1
$androidJar = Join-Path $plat.FullName 'android.jar'
Write-Host "build-tools $($bt.Name), $($plat.Name)"

$out = Join-Path $here 'build'
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
New-Item -ItemType Directory -Force "$out\gen", "$out\classes", "$out\dex" | Out-Null

function Invoke-Tool($exe, [string[]]$toolArgs) {
    & $exe @toolArgs
    if ($LASTEXITCODE -ne 0) { throw "$([IO.Path]::GetFileName($exe)) failed ($LASTEXITCODE)" }
}

# Resources and manifest
Invoke-Tool "$($bt.FullName)\aapt2.exe" @('compile', '--dir', "$here\res", '-o', "$out\res.zip")
Invoke-Tool "$($bt.FullName)\aapt2.exe" @('link', '-o', "$out\unsigned.apk", '-I', $androidJar,
    '--manifest', "$here\AndroidManifest.xml", '--java', "$out\gen", "$out\res.zip")

# Java -> classes -> dex
$sources = @(Get-ChildItem "$here\src", "$out\gen" -Recurse -Filter *.java | ForEach-Object FullName)
Invoke-Tool $javac (@('-nowarn', '-Xlint:-options', '-encoding', 'UTF-8', '--release', '8',
    '-classpath', $androidJar, '-d', "$out\classes") + $sources)
$classes = @(Get-ChildItem "$out\classes" -Recurse -Filter *.class | ForEach-Object FullName)
Invoke-Tool "$($bt.FullName)\d8.bat" (@('--release', '--min-api', '21', '--lib', $androidJar,
    '--output', "$out\dex") + $classes)

# Add classes.dex to the APK
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::Open("$out\unsigned.apk", 'Update')
try {
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, "$out\dex\classes.dex", 'classes.dex') | Out-Null
} finally { $zip.Dispose() }

# Align and sign (with the Android debug key, created if missing)
Invoke-Tool "$($bt.FullName)\zipalign.exe" @('-f', '-p', '4', "$out\unsigned.apk", "$out\aligned.apk")
$ks = Join-Path $env:USERPROFILE '.android\debug.keystore'
if (-not (Test-Path $ks)) {
    New-Item -ItemType Directory -Force (Split-Path $ks) | Out-Null
    Invoke-Tool $keytool @('-genkeypair', '-keystore', $ks, '-storepass', 'android', '-keypass', 'android',
        '-alias', 'androiddebugkey', '-keyalg', 'RSA', '-keysize', '2048', '-validity', '10000',
        '-dname', 'CN=Android Debug,O=Android,C=US')
}
$apk = "$out\LearningMD-Boox.apk"
Invoke-Tool "$($bt.FullName)\apksigner.bat" @('sign', '--ks', $ks, '--ks-pass', 'pass:android',
    '--key-pass', 'pass:android', '--out', $apk, "$out\aligned.apk")
Invoke-Tool "$($bt.FullName)\apksigner.bat" @('verify', $apk)
Write-Host "Built $apk"
