# Shihab Mahmud — Official F-Droid Repository

Official auto-updating **F-Droid repository** hosting open-source Android apps by **[Shihab Mahmud](https://github.com/shihabx01)**:

- **[TubePrime](https://github.com/shihabx01/tubeprime)** (`com.tubeprime.app`) — Ad-free open-source YouTube & Music client with Classic Flat & Liquid Glass themes.
- **[MusePrime](https://github.com/shihabx01/museprime)** (`com.museprime.app`) — Multi-account Muse client with isolated sessions and one-click switching.

## Add to F-Droid / Droid-ify / Neo Store

Open the landing page to scan the QR code or tap **Add to F-Droid**:
- **Landing Page & QR Code:** https://shihabx01.github.io/fdroid-repo/
- **Repository URL:** `https://shihabx01.github.io/fdroid-repo/repo`
- **SHA-256 Fingerprint:**
  ```
  BF 3B B2 C3 F6 E3 04 31 A4 3D D1 83 29 39 04 81 E7 35 AD 25 F5 56 8F D5 93 FC D0 3B 73 80 15 91
  ```

## How It Works
GitHub Actions automatically checks the latest signed GitHub Releases of every app listed in [`apps.json`](apps.json) every 6 hours, builds a signed F-Droid `index-v1.jar` + `index-v2.json` + `entry.jar` index using `fdroidserver`, and publishes it directly to GitHub Pages.
