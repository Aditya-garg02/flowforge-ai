using namespace System.Security.Cryptography
using namespace System.Security.Cryptography.X509Certificates

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$runtime = Join-Path (Split-Path -Parent $PSScriptRoot) '.flowforge-runtime'
$certDir = Join-Path $runtime 'production-tls'
$caPath = Join-Path $runtime 'production-ca.crt'

if (Test-Path -LiteralPath $certDir) {
    throw 'The disposable TLS directory already exists. Reuse it until expiry or remove it after stopping the verification stack.'
}

$now = [DateTimeOffset]::UtcNow
$caKey = [RSA]::Create(2048)
$leafKey = [RSA]::Create(2048)
try {
    $caRequest = [CertificateRequest]::new('CN=FlowForge verification CA', $caKey, [HashAlgorithmName]::SHA256, [RSASignaturePadding]::Pkcs1)
    $caRequest.CertificateExtensions.Add([X509BasicConstraintsExtension]::new($true, $false, 0, $true))
    $caRequest.CertificateExtensions.Add([X509KeyUsageExtension]::new(([X509KeyUsageFlags]::KeyCertSign -bor [X509KeyUsageFlags]::CrlSign), $true))
    $ca = $caRequest.CreateSelfSigned($now.AddMinutes(-10), $now.AddDays(7))
    try {
        $request = [CertificateRequest]::new('CN=localhost', $leafKey, [HashAlgorithmName]::SHA256, [RSASignaturePadding]::Pkcs1)
        $request.CertificateExtensions.Add([X509BasicConstraintsExtension]::new($false, $false, 0, $true))
        $request.CertificateExtensions.Add([X509KeyUsageExtension]::new(([X509KeyUsageFlags]::DigitalSignature -bor [X509KeyUsageFlags]::KeyEncipherment), $true))
        $serverAuth = [OidCollection]::new()
        [void]$serverAuth.Add([Oid]::new('1.3.6.1.5.5.7.3.1'))
        $request.CertificateExtensions.Add([X509EnhancedKeyUsageExtension]::new($serverAuth, $false))
        $san = [SubjectAlternativeNameBuilder]::new()
        $san.AddDnsName('localhost')
        $san.AddIpAddress([Net.IPAddress]::Loopback)
        $request.CertificateExtensions.Add($san.Build())
        $leaf = $request.Create($ca, $now.AddMinutes(-5), $now.AddDays(6), [RandomNumberGenerator]::GetBytes(16))
        try {
            New-Item -ItemType Directory -Path $certDir -Force | Out-Null
            $encoding = [Text.UTF8Encoding]::new($false)
            [IO.File]::WriteAllText((Join-Path $certDir 'fullchain.pem'), "$($leaf.ExportCertificatePem())`n$($ca.ExportCertificatePem())`n", $encoding)
            [IO.File]::WriteAllText((Join-Path $certDir 'privkey.pem'), "$($leafKey.ExportPkcs8PrivateKeyPem())`n", $encoding)
            [IO.File]::WriteAllText($caPath, "$($ca.ExportCertificatePem())`n", $encoding)
        } finally {
            $leaf.Dispose()
        }
    } finally {
        $ca.Dispose()
    }
} finally {
    $leafKey.Dispose()
    $caKey.Dispose()
}
Write-Output 'Created a disposable localhost TLS certificate and CA in the ignored runtime directory.'
