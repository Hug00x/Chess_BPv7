param(
    [Parameter(Mandatory = $true)][string]$Pcap,
    [string]$Tshark = 'C:\Program Files\Wireshark\tshark.exe'
)
$ErrorActionPreference = 'Stop'
$capturePath = (Resolve-Path -LiteralPath $Pcap).Path
$evidenceFolder = Split-Path -Parent $capturePath
if (-not (Test-Path -LiteralPath $Tshark)) {
    throw 'Indicar o caminho de tshark.exe no parâmetro -Tshark.'
}
& $Tshark --version | Set-Content -LiteralPath (Join-Path $evidenceFolder 'tshark-version.txt') -Encoding UTF8
if ($LASTEXITCODE -ne 0) { throw 'Falha ao consultar TShark.' }
$commonArgs = @('-n', '-r', $capturePath, '-o', 'bpv7.bp_compute_crc:TRUE')
& $Tshark @commonArgs -Y bpv7 -V |
    Set-Content -LiteralPath (Join-Path $evidenceFolder 'bpv7-dissection.txt') -Encoding UTF8
if ($LASTEXITCODE -ne 0) { throw 'Falha ao descodificar BPv7.' }
$tablePath = Join-Path $evidenceFolder 'bpv7-packets.csv'
& $Tshark @commonArgs -Y bpv7 -T fields -E header=y -E 'separator=,' -E quote=d `
    -e frame.number -e frame.time_epoch -e ip.src -e ip.dst `
    -e bpv7.primary.version -e bpv7.primary.src_uri -e bpv7.primary.dst_uri `
    -e bpv7.crc_type -e bpv7.crc_status |
    Set-Content -LiteralPath $tablePath -Encoding UTF8
if ($LASTEXITCODE -ne 0) { throw 'Falha ao exportar campos BPv7.' }
$contactVersions = @(& $Tshark @commonArgs -Y tcpcl.contact_hdr.version -T fields -e tcpcl.contact_hdr.version)
$malformedFrames = @(& $Tshark @commonArgs -Y '_ws.malformed || bpv7.block_failed_crc' -T fields -e frame.number)
$packets = @(Import-Csv -LiteralPath $tablePath -Encoding UTF8)
if ($packets.Count -eq 0) { throw 'Nenhum bundle BPv7 descodificado.' }
foreach ($packet in $packets) {
    if ($packet.'bpv7.primary.version' -ne '7') { throw 'Versão BP inesperada.' }
    if (-not $packet.'bpv7.crc_status') { throw 'CRC não verificado na captura.' }
    foreach ($status in $packet.'bpv7.crc_status'.Split(',')) {
        if ($status -ne '1') { throw 'Foi observado um CRC sem estado Good.' }
    }
}
if ($malformedFrames.Count -gt 0) { throw 'Foram observados frames inválidos; consultar a captura.' }
if ($contactVersions.Count -eq 0 -or @($contactVersions | Where-Object { $_ -ne '4' }).Count -gt 0) {
    throw 'Cabeçalho de contacto TCPCLv4 não confirmado.'
}
$report = [ordered]@{
    capture = (Split-Path -Leaf $capturePath)
    decoded_bundle_frames = $packets.Count
    tcpcl_contact_headers = $contactVersions.Count
    tcpcl_version = 4
    bp_version = 7
    present_crcs_verified_good = $true
    malformed_or_failed_crc_frames = $malformedFrames.Count
    caveat = 'Frames descodificados não equivalem a jogadas únicas. Blocos sem CRC não têm CRC validado.'
}
$report | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $evidenceFolder 'dissection-summary.json') -Encoding UTF8
$report | ConvertTo-Json

