# caddy-ip-filter

Generates a Caddy snippet that only allows requests from residential
networks of the configured countries and aborts everything else. Rebuilt at
container start, then once per day.

## Deployment — compose.yaml

```yaml
services:
  ipfilter:
    image: ghcr.io/knrdl/caddy-ip-filter:edge
    environment:
      COUNTRIES: DE,CH,AT
      ADDITIONAL_ALLOWED_CIDRS: 192.168.123.0/24
    volumes:
      - ./ipfilter:/out

  caddy:
    image: caddy:2-alpine
    depends_on:
      - ipfilter
    volumes:
      - ./ipfilter:/ipfilter:ro     # contains the ipfilter.caddy config file
```

`ADDITIONAL_ALLOWED_CIDRS` is an optional comma-separated list of CIDRs that
are always allowed, regardless of country or organization filtering.

## Caddy integration

```caddyfile
import /ipfilter/ipfilter.caddy

example.com {
	import ipfilter           # site block: aborts requests not on the allowlist
	reverse_proxy localhost:8080
}
```
