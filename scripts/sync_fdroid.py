#!/usr/bin/env python3
"""Sync latest signed GitHub Release APKs into a signed F-Droid repo + GitHub Pages site."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import qrcode
import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
FDROID_DIR = WORK / "fdroid"
REPO_DIR = FDROID_DIR / "repo"
META_DIR = FDROID_DIR / "metadata"
SITE_DIR = ROOT / "site"


def gh_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "shihabx01-fdroid-sync/1.0",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_json(url: str) -> Any:
    r = requests.get(url, headers=gh_headers(), timeout=30)
    r.raise_for_status()
    return r.json()


def fetch_text_optional(url: str) -> str | None:
    r = requests.get(url, headers={"User-Agent": "shihabx01-fdroid-sync/1.0"}, timeout=30)
    if r.status_code == 200:
        return r.text.strip()
    return None


def download_file(url: str, dst: Path, use_gh_auth: bool = False) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    headers = gh_headers() if use_gh_auth else {"User-Agent": "shihabx01-fdroid-sync/1.0"}
    with requests.get(url, headers=headers, stream=True, timeout=120) as r:
        r.raise_for_status()
        with dst.open("wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)


def find_android_sdk() -> str:
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env)
        if val and Path(val).is_dir():
            return val
    default = Path("/usr/local/lib/android/sdk")
    if default.is_dir():
        return str(default)
    raise RuntimeError("Android SDK not found in ANDROID_HOME / ANDROID_SDK_ROOT")


def format_fingerprint_spaced(fp: str) -> str:
    clean = re.sub(r"[^0-9A-Fa-f]", "", fp).upper()
    return " ".join(clean[i : i + 2] for i in range(0, len(clean), 2))


def sync_apps(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    REPO_DIR.mkdir(parents=True, exist_ok=True)
    META_DIR.mkdir(parents=True, exist_ok=True)
    synced: list[dict[str, Any]] = []

    for app in cfg["apps"]:
        pkg = app["id"]
        gh_repo = app["repo"]
        print(f"==> Syncing {app['name']} ({pkg}) from {gh_repo}")

        release = fetch_json(f"https://api.github.com/repos/{gh_repo}/releases/latest")
        tag = release.get("tag_name", "")
        release_url = release.get("html_url", f"https://github.com/{gh_repo}/releases")
        assets = release.get("assets", [])

        safe_tag = re.sub(r"[^A-Za-z0-9._-]+", "", tag or "")
        patterns = [re.compile(p, re.IGNORECASE) for p in app["apk_patterns"]]
        downloaded_apks: list[str] = []
        for asset in assets:
            name = asset.get("name", "")
            if not name.lower().endswith(".apk"):
                continue
            if any(p.search(name) for p in patterns):
                # Append release tag to filename if not already present so new releases never
                # overwrite an older APK URL and cause F-Droid "Hash not matching" errors.
                if safe_tag and safe_tag.lower() not in name.lower():
                    stem = name[:-4]
                    target_name = f"{stem}-{safe_tag}.apk"
                else:
                    target_name = name
                dst = REPO_DIR / target_name
                print(f"    Downloading {name} -> {target_name} ...")
                download_file(asset["browser_download_url"], dst)
                downloaded_apks.append(target_name)

        if not downloaded_apks:
            print(f"    WARNING: No matching APK assets found for {gh_repo} ({tag})")
            continue

        raw_base = f"https://raw.githubusercontent.com/{gh_repo}/main/fastlane/metadata/android/en-US"
        title = app.get("name") or fetch_text_optional(f"{raw_base}/title.txt") or pkg
        summary = app.get("summary") or fetch_text_optional(f"{raw_base}/short_description.txt") or title
        description = fetch_text_optional(f"{raw_base}/full_description.txt") or summary

        icon_dir = META_DIR / pkg / "en-US"
        icon_dir.mkdir(parents=True, exist_ok=True)
        icon_path = icon_dir / "icon.png"
        try:
            download_file(f"{raw_base}/images/icon.png", icon_path)
            has_icon = True
        except Exception as exc:
            print(f"    Note: could not fetch Fastlane icon ({exc}); fdroidserver will extract APK icon")
            has_icon = False

        # Sync phoneScreenshots if present in Fastlane metadata
        try:
            shots_api = f"https://api.github.com/repos/{gh_repo}/contents/fastlane/metadata/android/en-US/images/phoneScreenshots"
            r = requests.get(shots_api, headers=gh_headers(), timeout=20)
            if r.status_code == 200 and isinstance(r.json(), list):
                shots_dir = icon_dir / "phoneScreenshots"
                shots_dir.mkdir(parents=True, exist_ok=True)
                count = 0
                for item in r.json():
                    sname = item.get("name", "")
                    dl = item.get("download_url")
                    if dl and sname.lower().endswith((".png", ".jpg", ".jpeg")):
                        download_file(dl, shots_dir / sname)
                        count += 1
                if count:
                    print(f"    Downloaded {count} phoneScreenshot(s)")
        except Exception as exc:
            print(f"    Note: skipped phoneScreenshots ({exc})")

        meta_yml = {
            "Categories": app.get("categories", ["Internet"]),
            "License": app.get("license", "Unknown"),
            "AuthorName": cfg["repo"]["author"],
            "SourceCode": f"https://github.com/{gh_repo}",
            "IssueTracker": f"https://github.com/{gh_repo}/issues",
            "WebSite": f"https://github.com/{gh_repo}",
            "Name": title,
            "Summary": summary[:80],
            "Description": description,
            "AutoName": title,
        }
        (META_DIR / f"{pkg}.yml").write_text(
            yaml.safe_dump(meta_yml, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )

        synced.append(
            {
                "id": pkg,
                "name": title,
                "summary": summary,
                "license": app.get("license", "Open Source"),
                "repo": gh_repo,
                "tag": tag,
                "release_url": release_url,
                "apks": downloaded_apks,
                "has_icon": has_icon,
                "icon_src": icon_path if has_icon else None,
            }
        )
    return synced


def build_fdroid_index(cfg: dict[str, Any]) -> None:
    ks_path = FDROID_DIR / "keystore.p12"
    if not ks_path.exists():
        raise RuntimeError(f"Missing keystore at {ks_path}")

    repo_cfg = {
        "repo_url": cfg["repo"]["url"],
        "repo_name": cfg["repo"]["name"],
        "repo_description": cfg["repo"]["description"],
        "repo_icon": "repo-icon.png",
        "archive_older": 0,
        "keystore": str(ks_path),
        "repo_keyalias": os.environ["FDROID_KEY_ALIAS"],
        "keystorepass": os.environ["FDROID_KEYSTORE_PASS"],
        "keypass": os.environ["FDROID_KEY_PASS"],
        "sdk_path": find_android_sdk(),
    }

    # Copy repo icon from GitHub avatar or TubePrime icon
    repo_icon = FDROID_DIR / "repo-icon.png"
    try:
        download_file("https://github.com/shihabx01.png?size=256", repo_icon)
    except Exception:
        fallback = next(META_DIR.glob("*/en-US/icon.png"), None)
        if fallback:
            shutil.copy2(fallback, repo_icon)

    config_yml = FDROID_DIR / "config.yml"
    config_yml.write_text(
        yaml.safe_dump(repo_cfg, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    os.chmod(config_yml, 0o600)

    print("==> Running fdroid update ...")
    subprocess.run(
        ["fdroid", "update", "--use-date-from-apk", "--pretty", "--verbose"],
        cwd=FDROID_DIR,
        check=True,
    )


def build_site(cfg: dict[str, Any], synced: list[dict[str, Any]]) -> None:
    if SITE_DIR.exists():
        shutil.rmtree(SITE_DIR)
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    (SITE_DIR / ".nojekyll").write_text("", encoding="utf-8")

    # Copy F-Droid repo output (APKs, icons, index-v1.jar, index-v2.json, entry.jar)
    shutil.copytree(REPO_DIR, SITE_DIR / "repo")

    fp = cfg["repo"]["fingerprint"].upper()
    fp_spaced = format_fingerprint_spaced(fp)
    repo_url = cfg["repo"]["url"]
    fdroid_uri = f"fdroidrepos://{repo_url.removeprefix('https://')}?fingerprint={fp}"
    qr_target = f"{repo_url}?fingerprint={fp}"

    qr_img = qrcode.make(qr_target)
    qr_img.save(SITE_DIR / "repo-qr.png")

    assets_dir = SITE_DIR / "assets"
    assets_dir.mkdir(exist_ok=True)
    cards_html: list[str] = []
    for app in synced:
        icon_tag = ""
        if app["icon_src"] and Path(app["icon_src"]).exists():
            dst_icon = assets_dir / f"{app['id']}.png"
            shutil.copy2(app["icon_src"], dst_icon)
            icon_tag = f'<img class="app-icon" src="assets/{app["id"]}.png" alt="{app["name"]}" />'
        cards_html.append(
            f"""
        <div class="app-card">
          <div class="app-head">
            {icon_tag}
            <div>
              <h3>{app['name']} <span class="badge">{app['tag']}</span></h3>
              <div class="pkg">{app['id']} · {app['license']}</div>
            </div>
          </div>
          <p>{app['summary']}</p>
          <div class="app-links">
            <a class="btn-secondary" href="https://github.com/{app['repo']}" target="_blank" rel="noopener">GitHub Repo</a>
            <a class="btn-secondary" href="{app['release_url']}" target="_blank" rel="noopener">Direct APK</a>
          </div>
        </div>"""
        )

    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{cfg['repo']['name']}</title>
  <style>
    :root {{
      --bg: #0b0e14;
      --card: #141923;
      --border: #263042;
      --text: #f3f5f8;
      --muted: #98a4b8;
      --accent: #ef4444;
      --accent2: #3b82f6;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: radial-gradient(circle at top, #171e2d 0%, var(--bg) 55%);
      color: var(--text);
      line-height: 1.55;
      padding: 32px 16px 64px;
    }}
    .wrap {{ max-width: 820px; margin: 0 auto; }}
    .hero {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 20px;
      padding: 28px;
      display: grid;
      grid-template-columns: 1fr 196px;
      gap: 24px;
      align-items: center;
    }}
    @media (max-width: 680px) {{
      .hero {{ grid-template-columns: 1fr; text-align: center; }}
      .qr-box {{ margin: 0 auto; }}
    }}
    h1 {{ margin: 0 0 8px; font-size: 28px; letter-spacing: -0.02em; }}
    .sub {{ color: var(--muted); margin: 0 0 18px; font-size: 15px; }}
    .cta {{
      display: inline-block;
      background: linear-gradient(135deg, var(--accent), #dc2626);
      color: #fff;
      text-decoration: none;
      font-weight: 600;
      padding: 12px 20px;
      border-radius: 12px;
      margin-bottom: 14px;
    }}
    .field {{
      background: #0d1118;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px 12px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 11.5px;
      overflow-wrap: anywhere;
      color: #dbe3f0;
      margin-top: 8px;
      cursor: pointer;
    }}
    .field:active {{ border-color: var(--accent2); }}
    .label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); margin-top: 12px; }}
    .qr-box {{
      background: #fff;
      padding: 12px;
      border-radius: 16px;
      width: 196px;
      text-align: center;
    }}
    .qr-box img {{ width: 172px; height: 172px; display: block; }}
    .qr-cap {{ color: #111; font-size: 11px; font-weight: 600; margin-top: 4px; }}
    h2 {{ margin: 34px 0 14px; font-size: 20px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; }}
    .app-card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 20px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .app-head {{ display: flex; align-items: center; gap: 14px; }}
    .app-icon {{ width: 52px; height: 52px; border-radius: 12px; object-fit: cover; }}
    .app-card h3 {{ margin: 0; font-size: 18px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
    .badge {{
      font-size: 11px;
      background: rgba(59, 130, 246, 0.18);
      color: #93c5fd;
      border: 1px solid rgba(59, 130, 246, 0.35);
      padding: 2px 8px;
      border-radius: 999px;
    }}
    .pkg {{ font-size: 12px; color: var(--muted); font-family: ui-monospace, monospace; }}
    .app-card p {{ margin: 0; color: #cbd5e1; font-size: 14px; flex: 1; }}
    .app-links {{ display: flex; gap: 10px; flex-wrap: wrap; }}
    .btn-secondary {{
      text-decoration: none;
      color: var(--text);
      background: #1d2536;
      border: 1px solid var(--border);
      padding: 8px 13px;
      border-radius: 10px;
      font-size: 13px;
      font-weight: 500;
    }}
    footer {{ text-align: center; margin-top: 42px; color: var(--muted); font-size: 13px; }}
    footer a {{ color: #93c5fd; text-decoration: none; }}
  </style>
</head>
<body>
  <div class="wrap">
    <section class="hero">
      <div>
        <h1>{cfg['repo']['name']}</h1>
        <p class="sub">{cfg['repo']['description']}</p>
        <a class="cta" href="{fdroid_uri}">+ Add to F-Droid / Droid-ify</a>
        <div class="label">Repository URL (tap to copy)</div>
        <div class="field" onclick="navigator.clipboard?.writeText('{repo_url}');this.style.borderColor='#22c55e'">{repo_url}</div>
        <div class="label">SHA-256 Fingerprint (tap to copy)</div>
        <div class="field" onclick="navigator.clipboard?.writeText('{fp}');this.style.borderColor='#22c55e'">{fp_spaced}</div>
      </div>
      <div class="qr-box">
        <img src="repo-qr.png" alt="Scan to add F-Droid repo" />
        <div class="qr-cap">Scan in F-Droid / Droid-ify</div>
      </div>
    </section>

    <h2>Available Apps</h2>
    <div class="grid">
      {''.join(cards_html)}
    </div>

    <footer>
      Maintained by <a href="https://github.com/shihabx01">Shihab Mahmud</a> · Auto-synced from GitHub Releases
    </footer>
  </div>
</body>
</html>
"""
    (SITE_DIR / "index.html").write_text(html, encoding="utf-8")
    print(f"==> Built GitHub Pages site at {SITE_DIR} with {len(synced)} app(s)")


def main() -> int:
    cfg = json.loads((ROOT / "apps.json").read_text(encoding="utf-8"))
    synced = sync_apps(cfg)
    if not synced:
        print("ERROR: No apps were synced.", file=sys.stderr)
        return 1
    build_fdroid_index(cfg)
    build_site(cfg, synced)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
