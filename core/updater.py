"""GitHub-based version checker and safe self-updater (preserves local data/)."""

from __future__ import annotations

import io
import json
import logging
import shutil
import zipfile
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
VERSION_FILE = BASE_DIR / "version.json"


def _parse_ver(ver_str: str) -> tuple[int, ...]:
    parts = []
    for p in str(ver_str).strip().lstrip("v").split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def get_local_info() -> dict[str, Any]:
    """Read local version.json metadata."""
    if not VERSION_FILE.exists():
        return {"version": "1.0.0", "released_at": "", "notes": "", "github_repo": ""}
    try:
        return json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"version": "1.0.0", "released_at": "", "notes": "", "github_repo": ""}


async def check_for_update(repo_override: str = "") -> dict[str, Any]:
    """Check GitHub main branch version.json for a newer release."""
    local = get_local_info()
    local_ver = local.get("version", "1.0.0")
    repo = (repo_override or local.get("github_repo") or "").strip().strip("/")

    if not repo or "/" not in repo:
        return {
            "configured": False,
            "has_update": False,
            "local_version": local_ver,
            "remote_version": None,
            "notes": "",
            "repo": "",
            "download_url": "",
            "message": "ยังไม่ได้ตั้งค่า GitHub Repo (เช่น username/repo-name)",
        }

    raw_url = f"https://raw.githubusercontent.com/{repo}/main/version.json"
    repo_url = f"https://github.com/{repo}"
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(raw_url)
            if resp.status_code != 200:
                return {
                    "configured": True,
                    "has_update": False,
                    "local_version": local_ver,
                    "remote_version": None,
                    "notes": "",
                    "repo": repo,
                    "download_url": repo_url,
                    "message": f"ไม่พบ version.json บน GitHub (HTTP {resp.status_code})",
                }
            remote = resp.json()
            remote_ver = str(remote.get("version", local_ver))
            has_update = _parse_ver(remote_ver) > _parse_ver(local_ver)
            return {
                "configured": True,
                "has_update": has_update,
                "local_version": local_ver,
                "remote_version": remote_ver,
                "notes": remote.get("notes", ""),
                "released_at": remote.get("released_at", ""),
                "repo": repo,
                "download_url": repo_url,
                "message": (
                    f"พบเวอร์ชันใหม่ v{remote_ver}!"
                    if has_update
                    else f"คุณใช้เวอร์ชันล่าสุดแล้ว (v{local_ver})"
                ),
            }
    except Exception as exc:
        logger.warning("Update check failed: %s", exc)
        return {
            "configured": True,
            "has_update": False,
            "local_version": local_ver,
            "remote_version": None,
            "notes": "",
            "repo": repo,
            "download_url": repo_url,
            "message": f"เช็กอัปเดตไม่สำเร็จ: {exc}",
        }


async def apply_github_update(repo_override: str = "") -> tuple[bool, str]:
    """Download main.zip from GitHub and update code files while preserving data/."""
    local = get_local_info()
    repo = (repo_override or local.get("github_repo") or "").strip().strip("/")
    if not repo or "/" not in repo:
        return False, "กรุณาระบุ GitHub Repo (เช่น username/repo-name) ก่อนอัปเดต"

    zip_url = f"https://github.com/{repo}/archive/refs/heads/main.zip"
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            resp = await client.get(zip_url)
            if resp.status_code != 200:
                return False, f"ดาวน์โหลดอัปเดตไม่สำเร็จ (HTTP {resp.status_code})"

        zf = zipfile.ZipFile(io.BytesIO(resp.content))
        names = zf.namelist()
        if not names:
            return False, "ไฟล์อัปเดตว่างเปล่า"

        root_prefix = names[0].split("/")[0] + "/"
        updated_count = 0
        for member in zf.infolist():
            if member.is_dir():
                continue
            rel_path = member.filename
            if rel_path.startswith(root_prefix):
                rel_path = rel_path[len(root_prefix):]
            if not rel_path:
                continue
            # Never overwrite user's local database or settings
            if rel_path.startswith("data/") or rel_path.endswith(".db"):
                continue

            target_path = (BASE_DIR / rel_path).resolve()
            if BASE_DIR.resolve() not in target_path.parents and target_path != BASE_DIR.resolve():
                continue
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, open(target_path, "wb") as dst:
                shutil.copyfileobj(src, dst)
            updated_count += 1

        return True, f"อัปเดตไฟล์สำเร็จ {updated_count} ไฟล์! กรุณาปิดแล้วเปิด start.bat ใหม่อีกครั้ง (ข้อมูลพอร์ตเดิมยังอยู่ครบ)"
    except Exception as exc:
        logger.exception("Apply update failed: %s", exc)
        return False, f"อัปเดตล้มเหลว: {exc}"
