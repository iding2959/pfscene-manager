---
name: pfscene-manager-en
description: "pfSense firewall operations for agents: manage port forwards (Firewall → NAT → Port Forward) — list, add, edit, delete, enable/disable, apply, resolve targets by hostname, export and declarative sync; includes the GUI form protocol (save=Save, usepost, csrf-magic, port select+cust pairs, associated filter rules) and field-tested pitfalls. Use when the user mentions pfSense, port forwarding, NAT, DNAT, publishing an internal port, firewall allow rules, or pfscene."
license: MIT
metadata:
  author: iding2959
  version: "0.1.0"
  language: en
  tested: "pfSense CE 2.7.2-RELEASE (Chinese UI, self-signed cert, port 8442)"
---

# pfSense management (pfscene-manager, English entry)

Agent-facing operation surface for pfSense. The core capability is **port forwarding**: list, add, edit, delete, enable/disable, apply — plus treating rules as configuration (diff / sync).

Two backends, picked automatically: **api** when `pfSense-pkg-RESTAPI` is installed
(`--backend auto` probes `/api/v2/system/version`), otherwise **gui**, which drives the WebGUI forms.
pfSense has no official API; the package is third-party, so both paths must work. The protocol is documented in [../pfscene-manager/references/endpoints.md](../pfscene-manager/references/endpoints.md) and the pitfalls in [../pfscene-manager/references/pitfalls.md](../pfscene-manager/references/pitfalls.md).

Both skills are installed together by default; the CLI and reference files live under `../pfscene-manager/`.

## Quick start

```bash
export PFSENSE_URL=https://192.168.0.234:8442 PFSENSE_USER=admin PFSENSE_PASS='***'

python3 ../pfscene-manager/scripts/pfscene.py health       # reachable? version? rule count? pending changes?
python3 ../pfscene-manager/scripts/pfscene.py pf list      # all port forwards
python3 ../pfscene-manager/scripts/pfscene.py pf add --port 25565 --target 192.168.1.52 --desc "game" --apply
```

`--target` accepts an IP, a hostname (resolved through ARP / DHCP leases / static mappings / DNS overrides), or `IP:port`.

## Configuration

Priority: CLI flags > environment > config file > defaults. Never hardcode credentials.

| Item | Flag | Env | Config key |
|---|---|---|---|
| URL | `--url` | `PFSENSE_URL` | `url` |
| User | `--user` | `PFSENSE_USER` | `username` |
| Password | `--password` | `PFSENSE_PASS` | `password` |
| Timeout | `--timeout` | - | `timeout` |
| TLS verify | `--verify` | - | `verify` |
| Backend | `--backend auto\|api\|gui` | `PFSENSE_BACKEND` | `backend` |

Config file: `~/.pfscene/config.json` (`chmod 600`).

```json
{ "url": "https://192.168.0.234:8442", "username": "admin", "password": "***" }
```

pfSense ships a **self-signed certificate**, so TLS verification is off by default; `--verify` turns it on.

Exit codes: `0` ok, `1` session/page error, `2` usage error, `130` interrupted.

## Command table

| Command | Purpose |
|---|---|
| `health` | URL / version / rule count / pending changes / WAN IPv4 |
| `wan` | WAN IP, gateway, MAC, link state |
| `hosts [--search S]` | Internal host index (ARP + DHCP leases + static mappings + DNS overrides, merged by IP) |
| `aliases` | Firewall aliases (IP / port / URL) |
| `sep` | Separators inside the port-forward list (read-only) |
| `pf list [--search S] [--state enabled\|disabled] [--json]` | List rules |
| `pf get <id> [--json]` | Full fields of one rule (reads the edit form — authoritative) |
| `pf add --port P --target T [...] [--apply] [--dry-run]` | Create |
| `pf set <id> [...] [--apply] [--dry-run]` | Update (only the flags you pass) |
| `pf del <id>... --yes [--apply]` | Delete (removes the associated filter rule too) |
| `pf enable <id>...` / `pf disable <id>...` | Toggle (idempotent) |
| `pf apply` | Apply pending NAT changes (reload filter) |
| `pf export [--file F]` | Export a declarative JSON spec |
| `pf diff --file F [--json]` | Compare spec with the live box |
| `pf sync --file F [--prune --yes] [--apply]` | Converge the box to the spec |
| `api <METHOD> <PATH> [--data JSON]` | Escape hatch for any REST endpoint |
| `raw --get PATH` / `raw --post PATH --data k=v [--out F]` | Escape hatch for any GUI page |

### Port-forward flags (`pf add` / `pf set`)

`--port` (range `8000-8010` ok), `--port-end`, `--target` (IP / hostname / `IP:port`), `--target-port`, `--proto tcp|udp|tcp/udp|any`, `--iface` (default `wan`), `--dst wanip|any|IP|alias`, `--src`, `--desc`, `--no-assoc`, `--pass-rule`, `--nat-reflection default|enable|purenat|disable`, `--disabled`, `--apply`, `--dry-run`.

## Semantics that matter

1. **Two-phase writes.** Posting a form only edits `config.xml`. Rules take effect after the "Apply changes" banner is submitted: `pfscene pf apply` (or `--apply` on the write command).
2. **Toggling is idempotent.** `pf enable/disable` reports "skipped" when the rule is already in that state.
3. **Deleting a rule also deletes its associated filter rule** (verified: the firewall rule disappears from `firewall_rules.php`).
4. **`pf set` is incremental.** It reads the edit form first and only overwrites the fields you passed.
5. **Hostname resolution depends on live data.** Many sites use static IPs with no DHCP leases and empty ARP hostnames — pass IPs in that case.

## Playbooks

Full versions in [../pfscene-manager/references/playbooks.md](../pfscene-manager/references/playbooks.md). The common ones:

```bash
# publish a new port
pfscene pf add --port 25565 --target 192.168.1.52 --desc "game" --dry-run
pfscene pf add --port 25565 --target 192.168.1.52 --desc "game" --disabled
pfscene pf enable <id> --apply

# audit an inherited firewall
pfscene pf list --state disabled
pfscene pf export --file audit.json

# migrate a set of rules to a new host
pfscene pf export --file old.json
jq '.forwards |= map(.target="192.168.1.62")' old.json > new.json
pfscene pf diff --file new.json && pfscene pf sync --file new.json --apply

# why is a forward not working?
pfscene health                  # 1) pending changes?
pfscene pf list --search <kw>   # 2) disabled? associated rule present?
pfscene pf get <id>             # 3) proto / ports / dst correct?
```

## Applying changes (differs per backend)

| Backend | Detect pending | Apply |
|---|---|---|
| gui | the "NAT configuration has been changed" banner | `POST /firewall_nat.php (apply=1)` |
| api | `GET /api/v2/firewall/apply` → `applied=false` | `POST /api/v2/firewall/apply` — its response is a pre-call snapshot, poll ~1-3s |

Package install, version matrix and field mapping: [../pfscene-manager/references/api.md](../pfscene-manager/references/api.md).

## GUI form protocol (when you need raw curl)

```
login    GET  /                                  → csrfMagicToken
         POST /  usernamefld=…&passwordfld=…&login=Login&__csrf_magic=…
list     GET  /firewall_nat.php                  → table#ruletable, rows tr#fr<id>
create   POST /firewall_nat_edit.php             → MUST include save=Save
edit     POST /firewall_nat_edit.php?id=<id>     → save=Save + id + associated-rule-id
delete   POST /firewall_nat.php?act=del&id=<id>  → usepost: GET does nothing
toggle   POST /firewall_nat.php?act=toggle&id=<id>
apply    POST /firewall_nat.php (apply=1)        → only when the "NAT config changed" banner is present
```

## Top pitfalls

- **A POST without `save=Save` silently does nothing**: the page re-renders with no error and the rule is never created. Check the final URL, not the status code.
- **`?act=del|toggle` require POST + CSRF**; a GET just returns the list page.
- **CSRF tokens are per page** (timestamped) — fetch a fresh one before each write.
- **Ports are select + `_cust` pairs**; the "other" option has an empty value, so send both fields.
- **Single-port rules get `dstendport` backfilled** to the start port; normalize when reading.
- **`filter-rule-association` (create) becomes `associated-rule-id` (edit)**; failing to send it back breaks the association.
- **`/api/v2/*` 404 means the package is not installed**, not a wrong URL.
- **WAN address lives in a `<dl>`, not a table** on `status_interfaces.php`.
- **Alias page defaults to the IP tab**; use `?tab=all`.

## Safety boundaries

| Action | Guard |
|---|---|
| Delete | requires `--yes` |
| Bulk delete during sync | needs `prune_descr_prefix` in the spec + `--prune` + `--yes` |
| Making changes live | never automatic; `--apply` required |
| Update | full read-back of the form, only managed fields overwritten |
| Credentials | flags/env/config only; nothing in the repo |

Never do these without explicit user confirmation: change WAN/interface configuration, edit filter rules directly (`firewall_rules.php`), touch 1:1 NAT or outbound NAT, reboot or halt the box.