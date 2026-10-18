# Open DramaGenAI as `http://neowhite:8000`

Current setup (checked 2026-10-18):

| Item | Value |
|---|---|
| PC name | `NeoWhite-Syahmi` |
| Wi-Fi IP | `192.168.0.212` (DHCP, so it can change) |
| Wi-Fi MAC | `58-1C-F8-3B-0B-E6` |
| Router / gateway | `192.168.0.1` |
| PC DNS | 8.8.8.8 / 8.8.4.4 (set manually on the PC; phones use the router) |

## How names get resolved

```mermaid
flowchart LR
  P[Phone types neowhite:8000] --> Q{Who answers 'neowhite'?}
  Q -->|Router DNS has an entry| R[192.168.0.212 ✓ works on every device]
  Q -->|No router entry| F[Phone asks the internet DNS → not found ✗]
  P2[Phone types neowhite.local:8000] --> M[mDNS: the PC answers itself ✓ iPhone / Android 12+]
```

| Method | What you type | Works on | Effort |
|---|---|---|---|
| A. Rename PC only | `neowhite.local:8000` on phones, `neowhite:8000` on other Windows PCs | iPhone, most Android 12+, Windows | 2 min |
| **B. A + router DNS entry** | `neowhite:8000` everywhere | All devices on the Wi-Fi | 10 min, needs router support |
| C. Local DNS server on the PC | `neowhite:8000` | Devices whose DNS you point at the PC | 30 min, for routers without (B) |

Do **Step 1 and 2** in every case, then **Step 3** for the bare name.

## Step 1: Give the PC a fixed IP (DHCP reservation)

Without this the router may hand the PC a different IP later and the name would point to the wrong place.

1. On the PC, open `http://192.168.0.1` and sign in to the router admin page (the password is often on the router's sticker).
2. Find **DHCP → Address Reservation** (TP-Link), **LAN → DHCP Static Lease** (Huawei/ZTE/Asus "Manually Assigned IP"), or similar.
3. Add a reservation:
   - MAC: `58-1C-F8-3B-0B-E6`
   - IP: `192.168.0.212`
   - Name: `neowhite`
4. Save. Reboot the router if it asks.

## Step 2: Rename the PC to `NEOWHITE`

1. **Settings → System → About → Rename this PC**.
2. Type `NEOWHITE` and click **Next**, then **Restart now**.
3. After the restart, test on the PC:
   ```
   ping neowhite
   ```
   It should reply from `192.168.0.212` (or `::1`, which also means "this PC").
4. On your phone (same Wi-Fi), open `http://neowhite.local:8000`.

Notes:
- The DramaGenAI services keep working after a rename. Nothing in the app depends on the PC name.
- Your Windows sign-in, files and apps are not affected. Some licences that bind to the PC name may ask you to sign in again.

## Step 3: Add `neowhite` to the router's DNS (bare name for every device)

1. In the router admin page, look for one of these:
   - **DNS → Local DNS / Static DNS / Host Records**
   - **LAN → Hostname mapping**
   - On Asus: **LAN → DHCP Server → "Enable Manual Assignment"**. The device name you set there becomes resolvable.
2. Add a record: `neowhite` → `192.168.0.212`.
3. Make sure the router hands itself out as DNS. That's the default; check that **DHCP → Primary DNS** is `192.168.0.1` or empty, not 8.8.8.8.
4. On the phone, turn Wi-Fi off and on to refresh DNS. Then open **`http://neowhite:8000`**.
   - Type the `http://` the first time. Otherwise the mobile browser may search Google for "neowhite:8000".
   - After the first visit, the browser suggests it, and you can add it to the home screen (Share → Add to Home Screen).

Many routers register DHCP hostnames automatically. After Step 2 you might find `http://neowhite:8000` already works, or `http://neowhite.lan:8000` / `http://neowhite.home:8000`.

### If your router has no local DNS option: Method C

Install a small DNS server on the PC, such as **Technitium DNS Server** (free). Add a zone record `neowhite → 192.168.0.212`, set it to forward everything else to 8.8.8.8, then set the router's DHCP **Primary DNS = 192.168.0.212**. Every device then resolves `neowhite`. The catch is that if the PC is off, devices on the Wi-Fi lose DNS until the router's secondary DNS (8.8.8.8) takes over.

## Don't forget the firewall (one time, admin PowerShell)

Your Wi-Fi is set as a **Public** network, which blocks incoming connections. Allow port 8000:

```powershell
New-NetFirewallRule -DisplayName "DramaGenAI" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Any
```

Or switch the network to Private: **Settings → Network & internet → Wi-Fi → (your network) → Private network**.

## Quick test checklist

- [ ] `http://192.168.0.212:8000` opens on the phone (firewall is OK)
- [ ] `http://neowhite.local:8000` opens on the phone (rename + mDNS OK)
- [ ] `http://neowhite:8000` opens on the phone (router DNS OK)
