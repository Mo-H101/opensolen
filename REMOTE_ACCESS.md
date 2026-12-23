# OpenSolen Remote & Phone Access Guide (`v1.6`)

Use OpenSolen cleanly and securely from your iPhone or Android phone while keeping your desktop localhost workflow effortless.

---

## 1. Set Your Passphrase / PIN (`backend\.env`)

Before exposing OpenSolen outside localhost, add a strong passphrase or PIN to `backend\.env` (copy from `backend\env.example` if needed):

```env
OPENSOLEN_ACCESS_TOKEN=your-strong-passphrase-or-pin
OPENSOLEN_AUTH_LOCALHOST_BYPASS=true
OPENSOLEN_SESSION_TTL_HOURS=168
```

- **How it works:** OpenSolen signs an `HttpOnly`, `SameSite=Lax` cookie (`opensolen_session`) with `HMAC-SHA256` derived from `OPENSOLEN_ACCESS_TOKEN` (the raw passphrase is never stored in the cookie). Rotating `OPENSOLEN_ACCESS_TOKEN` immediately invalidates all active sessions.
- **Host PC convenience:** With `OPENSOLEN_AUTH_LOCALHOST_BYPASS=true`, opening OpenSolen directly on your host PC (`127.0.0.1`) skips the lock screen—while any proxied request (including `tailscale serve` with `X-Forwarded-For` or `Tailscale-User-Login`) **always** requires login.
- **Brute-force protection:** `POST /api/auth/login` throttles repeated failed attempts per IP (`429 Too Many Requests` with `Retry-After`).

---

## 2. Recommended: Private HTTPS via Tailscale (`tailscale serve`)

**Tailscale** gives you private WireGuard encryption plus a real `https://<machine>.ts.net` certificate—which unlocks **phone microphone dictation** and **installable PWA Home Screen mode** on both iOS and Android without opening any router ports.

1. Install [Tailscale](https://tailscale.com) on your Windows PC and on your phone, signed into the same Tailnet.
2. Start OpenSolen in single-origin remote mode (builds `frontend\dist` automatically if missing and serves everything from `:8080` bound safely to `127.0.0.1`):
   ```powershell
   .\start-opensolen.ps1 -Remote
   ```
   *(Pass `-Rebuild` after updating frontend code.)*
3. Expose OpenSolen privately to your Tailnet over HTTPS:
   ```powershell
   tailscale serve --bg https / http://127.0.0.1:8080
   ```
4. Open the `https://<your-pc>.<your-tailnet>.ts.net` URL printed by Tailscale on your phone and unlock OpenSolen with your `OPENSOLEN_ACCESS_TOKEN`.

To stop serving via Tailscale later:
```powershell
tailscale serve reset
```

---

## 3. Optional: Home Wi-Fi LAN Mode

If you only need access on your local home Wi-Fi (note: plain HTTP on LAN will not allow browser microphone dictation on iOS/Android due to browser secure-context rules):

1. Ensure `OPENSOLEN_ACCESS_TOKEN` is set in `backend\.env` (the launcher refuses `-BindLan` without a configured token).
2. Run:
   ```powershell
   .\start-opensolen.ps1 -Remote -BindLan
   ```
3. Allow TCP port `8080` on your **Private** Windows Firewall profile if prompted.
4. Open the `http://<your-pc-lan-ip>:8080` URL printed by the launcher on your phone.

---

## 4. Install OpenSolen as a Home Screen App (PWA)

### iPhone / iPad (Safari)
1. Open your OpenSolen HTTPS URL in **Safari**.
2. Tap the **Share** button (square with upward arrow).
3. Scroll down and tap **Add to Home Screen**, then tap **Add**.
4. Launch **OpenSolen** from your Home Screen for a full-screen, native-feeling Obsidian/Alabaster experience.

### Android (Chrome)
1. Open your OpenSolen HTTPS URL in **Chrome**.
2. Tap the **⋮** menu (or the install banner) and select **Install app** / **Add to Home screen**.
3. Confirm **Install** to launch OpenSolen standalone from your home screen or app drawer.
