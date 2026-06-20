# dnsauto

Automatic Cloudflare DNS records for Docker containers.

`dnsauto` watches Docker container start/stop events and creates, updates, or
deletes Cloudflare DNS records based on labels attached to each container. It's
useful for homelab or single-host deployments where you want DNS to follow
ephemeral containers without a separate service discovery layer.

## How it works

1. Listens to the Docker event stream for `start` / `stop` events on containers
   labelled `dnsauto.enable=true`.
2. On **start**: reads the container's `dnsauto.cf.record` label and either
   creates a new record or updates it if the target content changed.
3. On **stop**: looks up the record and deletes it if it exists.

Records are created with TTL `1` (automatic) and a `Managed by dnsauto`
comment.

## Container labels

| Label | Required | Description |
|---|---|---|
| `dnsauto.enable` | yes | Must be `true` for the container to be watched. |
| `dnsauto.cf.record` | yes (for DNS ops) | The record name, e.g. `app.example.com`. |

Example:

```bash
docker run -d \
  --label dnsauto.enable=true \
  --label dnsauto.cf.record=app.example.com \
  nginx
```

## Configuration

All options are available as CLI flags or environment variables.

| Flag | Env var | Default | Description |
|---|---|---|---|
| `--record-type` | `RECORD_TYPE` | `A` | Record type: `A` or `CNAME`. |
| `--ip` | `RECORD_TYPE_A_IP` | — | Target IP for A records (required for type `A`). |
| `--target` | `RECORD_TYPE_CNAME_TARGET` | — | Target host for CNAME records (required for type `CNAME`). |
| `--allowed-suffix` | `ALLOWED_SUFFIX` | — | Restrict record names to this domain suffix. Recommended when the token has access to multiple zones. |

The Cloudflare token is read from `CLOUDFLARE_API_TOKEN` (required). The token
should have edit access to the target DNS zone.

### Zone selection

- If `--allowed-suffix` is set, the matching zone is derived from the suffix.
  On multiple matches the most specific zone is used.
- If unset and the token has access to exactly one zone, that zone is used.
- If unset and the token has access to more than one zone, `dnsauto` exits with
  an error listing the available zones.

## Running

### With Docker

Build the image:

```bash
docker build -t dnsauto .
```

Run it on the Docker host, mounting the Docker socket and providing the token
plus the A-record IP (or CNAME target):

```bash
docker run -d --name dnsauto \
  --restart unless-stopped \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -e CLOUDFLARE_API_TOKEN=cf_token_here \
  -e RECORD_TYPE_A_IP=203.0.113.10 \
  -e ALLOWED_SUFFIX=example.com \
  dnsauto
```

### Locally

Requires Python 3.14+ (managed with [uv](https://docs.astral.sh/uv/) and
[mise](https://mise.jdx.dev/)).

```bash
uv run python main.py --record-type A --ip 203.0.113.10 --allowed-suffix example.com
```

## Development

Install dev dependencies (including `pytest`) with `uv sync`, then:

```bash
uv run pytest
```

## License

MIT
