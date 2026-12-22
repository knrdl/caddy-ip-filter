import csv, fnmatch, os, shutil, sys, urllib.request
from ipaddress import ip_network, IPv4Network, IPv6Network, collapse_addresses
from pathlib import Path

BASE = Path(__file__).parent
CSV_URL = 'https://ip.guide/bulk/networks.csv'
try:
    DOWNLOAD_TIMEOUT = float(os.environ.get('DOWNLOAD_TIMEOUT', '60'))
    if DOWNLOAD_TIMEOUT <= 0:
        raise ValueError
except ValueError:
    print('error: DOWNLOAD_TIMEOUT must be a positive number of seconds', file=sys.stderr)
    sys.exit(1)

# Fixed paths in the standard temp folder; each run overwrites them.
TMP_DIR = Path('/tmp')
CSV_PATH = TMP_DIR / 'networks.csv'

# Output directory for ipfilter.caddy (env var OUT_DIR, default: script
# directory). In Docker this points at a volume so the output lives outside
# the script directory.
OUT_DIR = Path(os.environ.get('OUT_DIR', BASE))
OUT_PATH = OUT_DIR / 'ipfilter.caddy'

# Countries whose residential networks are allowlisted; everything else is
# blocked. Required: comma-separated 2-letter ISO codes via the COUNTRIES
# env var (no default). Note: 'country' in the CSV is the ASN registration
# country, not a geolocation.
COUNTRIES = {c.strip().upper() for c in os.environ.get('COUNTRIES', '').split(',') if c.strip()}
if not COUNTRIES:
    print('error: COUNTRIES env var is required; set e.g. COUNTRIES=DE,CH,AT', file=sys.stderr)
    sys.exit(1)
invalid = sorted(c for c in COUNTRIES if len(c) != 2 or not c.isalpha())
if invalid:
    print(f"error: invalid country code(s) {', '.join(invalid)}; use 2-letter ISO codes, e.g. COUNTRIES=DE,CH,AT", file=sys.stderr)
    sys.exit(1)

# Optional comma-separated CIDRs that are always allowed.
ADDITIONAL_ALLOWED_CIDRS = []
for cidr in os.environ.get('ADDITIONAL_ALLOWED_CIDRS', '').split(','):
    cidr = cidr.strip()
    if not cidr:
        continue
    try:
        ADDITIONAL_ALLOWED_CIDRS.append(ip_network(cidr, strict=False))
    except ValueError:
        print(f"error: invalid CIDR in ADDITIONAL_ALLOWED_CIDRS: {cidr}", file=sys.stderr)
        sys.exit(1)

# Cloud and hosting providers: these ranges are never residential, even when
# registered in an allowed country. Patterns are matched case-sensitively
# (fnmatch) against the CSV 'organization' column.
BLOCK_ORGS = {
    # Global cloud and hosting providers
    'Amazon*', 'AWS*', 'Google*', 'Microsoft*', 'Oracle*', 'IBM*', 'SoftLayer*',
    'Alibaba*', 'Tencent*', 'Huawei*', 'Baidu*', 'Rackspace*', 'DigitalOcean*',
    'Vultr*', 'Constant Company*', 'Linode*', 'OVH*', 'Online.net*', 'Dedibox*',
    'Kimsufi*', 'Scaleway*', 'Leaseweb*', 'Kamatera*', 'Exoscale*',
    'Hostinger*', 'GoDaddy*', 'Bluehost*', 'HostGator*', 'DreamHost*',
    'Liquid Web*', 'SiteGround*', 'InMotion*', 'HostPapa*', 'Namecheap*',
    'Backblaze*', 'Wasabi*', 'Hivelocity*', 'HostUS*', 'Datapacket*', 'M247*',
    'Psychz*', 'ColoCrossing*', 'Quadranet*', 'Sharktech*', 'FranTech*',
    'RackNerd*', 'Hostwinds*', 'Equinix*',
    # Hosters and datacenters present in the DE/CH/ES data
    'Hetzner*', 'Contabo*', 'netcup*', 'IONOS*', 'Strato GmbH*', 'Host Europe*',
    'PlusServer*', 'Core-Backbone*', 'GHOSTnet*', 'velia.net*', 'firstcolo*',
    'intercolo*', 'xTom*', '3xK*', 'IP-Projects*', 'dogado*', 'NorthC*',
    'SysEleven*', 'hosttech*', '23M*', 'Globalways*', '1337 Services*',
    'Neue Medien Muennich*', 'Keyweb*', 'webgo*', 'Hostpoint*', 'cyon*',
    'Infomaniak*', 'green.ch*', 'netplus.ch*', 'ungleich*', 'VTX Services*',
    'Mittwald*', 'Artfiles*', 'Plus.line*', 'Portunity*', 'Zantan*',
    'servinga*', 'NUXOA*', 'uvensys*', 'tal.de*', 'noris network*', 'WIIT*',
    'myLoc*', 'marbis*', 'dataforest*', 'SOPRADO*', 'x-ion*', 'comtrance*',
    'proinity*', 'Northern Data*', 'Alhambra Systems*', 'RelAix*',
    'ColocationIX*', '*Trusted-Colo*', 'Colobridge*', 'NTS Colocation*',
    'Infrastructure Switzerland Colo*', 'Vautron*', 'First Server*',
    'FIRST SERVER*', 'Servermeile*', 'Server-Ware*', 'Serverhelden*',
    'ServerGurus*', 'Happyware Server*', 'Hostserver*', '*Megaservers*',
    # Generic keywords, validated against the current data. Known false
    # positives are listed in BLOCK_ORGS_EXCLUDE below; re-check matches
    # when the CSV updates.
    '*Hosting*', '*hosting*', '*HOSTING*',
    '*Cloud*', '*cloud*', '*CLOUD*',
    '*Datacenter*', '*datacenter*', '*Data Center*', '*data center*',
    '*Webhosting*', '*webhosting*', '*Webhost*', '*webhost*',
}

# Matched by the patterns above but not cloud/hosting providers.
BLOCK_ORGS_EXCLUDE = {
    'SoundCloud*',                # music streaming
    'JobCloud*',                  # job platform
    'Google Fiber*',              # residential ISP
    'Amazonia*',                  # satellite operator, not Amazon
    'Cloud 9 Wireless*',          # wireless ISP
    'Cloudlasers*',               # broadband ISP
    'CLOUDNET INTERNET SERVICE*', # ISP
    'Bangla Trac*',               # self-described "ISP and Cloud Services"
    'Cloudwifi*',                 # hotspot operator, guests are end users
    'CLOUDWIFI*',                 # hotspot operator, guests are end users
}

def download():
    print(f'downloading {CSV_URL} ...')
    # The server rejects the default 'Python-urllib' user agent with 403.
    req = urllib.request.Request(CSV_URL, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp, open(CSV_PATH, 'wb') as f:
        shutil.copyfileobj(resp, f)


def publish(lines):
    """Write the snippet to a fixed temp path in /tmp, then copy it over
    OUT_PATH (overwrites any previous allowlist)."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = TMP_DIR / OUT_PATH.name
    with open(tmp_path, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    shutil.copyfile(tmp_path, OUT_PATH)


def main():
    download()
    allowed: set[IPv4Network | IPv6Network] = set(ADDITIONAL_ALLOWED_CIDRS)

    with open(CSV_PATH) as f:
        reader = csv.reader(f)
        next(reader, None)  # skip the headers
        for row in reader:
            try:
                network, asn, organization, country = row
            except ValueError:
                print(f'error: skipping malformed row (expected 4 columns, got {len(row)}): {row}', file=sys.stderr)
                continue  # malformed row: wrong column count
            if country not in COUNTRIES:
                continue
            # Cloud/hosting providers are never residential, even when
            # registered in an allowed country.
            blocked_org = any(fnmatch.fnmatchcase(organization, pat) for pat in BLOCK_ORGS)
            excluded = any(fnmatch.fnmatchcase(organization, pat) for pat in BLOCK_ORGS_EXCLUDE)
            if blocked_org and not excluded:
                continue
            try:
                allowed.add(ip_network(network, strict=False))
            except ValueError:
                print(f'error: skipping unparseable network {network!r} (org: {organization})', file=sys.stderr)
                continue  # unparseable network entry

    v4 = sorted(collapse_addresses(n for n in allowed if n.version == 4))
    v6 = sorted(collapse_addresses(n for n in allowed if n.version == 6))
    networks = [n.with_prefixlen for n in v4 + v6]
    countries = ', '.join(sorted(COUNTRIES))

    # Caddy snippet: allow only the listed networks, abort all others.
    # Usage: import ipfilter.caddy at the top of the Caddyfile, then
    # "import ipfilter" inside each site block.
    lines = [
        '(ipfilter) {',
        '    @ipfilter_blocked not remote_ip ' + ' '.join(networks),
        '    handle @ipfilter_blocked {',
        '        abort',
        '    }',
        '}',
    ]

    publish(lines)
    print(f'allowlist: {len(v4)} IPv4, {len(v6)} IPv6 networks ({countries}) -> {OUT_PATH}')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        print(f'error: {type(e).__name__}: {e}', file=sys.stderr)
        sys.exit(1)
