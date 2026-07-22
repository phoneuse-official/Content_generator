from __future__ import annotations

import hashlib
import io
import mimetypes
import subprocess
import uuid
from pathlib import Path

from PIL import Image, ImageOps

from .config import Settings
from .models import AssetRole, InputAsset, RightsStatus
from .storage import Store


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v"}


def _safe_filename(value: str) -> str:
    name = Path(value).name.replace("\x00", "").strip()
    if not name or name in {".", ".."}:
        raise ValueError("Upload requires a valid filename.")
    return "".join(char if char.isalnum() or char in "._- " else "_" for char in name)[:160]


class AssetImporter:
    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store

    def import_bytes(
        self,
        filename: str,
        payload: bytes,
        role: AssetRole,
        rights_status: RightsStatus,
        *,
        origin: str = "operator_upload",
    ) -> InputAsset:
        safe_name = _safe_filename(filename)
        suffix = Path(safe_name).suffix.lower()
        if len(payload) > self.settings.max_upload_bytes:
            raise ValueError("Upload exceeds the configured size limit.")
        if suffix not in IMAGE_SUFFIXES | VIDEO_SUFFIXES:
            raise ValueError("Only PNG, JPEG, WebP, MP4, MOV, and M4V files are accepted.")
        asset_id = f"asset-{uuid.uuid4().hex[:16]}"
        directory = self.settings.uploads_root / asset_id
        directory.mkdir(parents=True, exist_ok=False)
        target = directory / safe_name
        target.write_bytes(payload)
        metadata: dict[str, object] = {}
        try:
            if suffix in IMAGE_SUFFIXES:
                metadata = self._validate_image(target)
            else:
                metadata = self._validate_video(target)
        except Exception:
            target.unlink(missing_ok=True)
            directory.rmdir()
            raise
        asset = InputAsset(
            id=asset_id,
            filename=safe_name,
            stored_path=str(target.resolve()),
            mime_type=mimetypes.guess_type(safe_name)[0] or "application/octet-stream",
            byte_size=len(payload),
            sha256=hashlib.sha256(payload).hexdigest(),
            role=role,
            rights_status=rights_status,
            origin=origin,
            metadata=metadata,
        )
        self.store.add_asset(asset)
        return asset

    def sample_video_frames(self, asset: InputAsset, count: int = 4) -> list[Path]:
        source = Path(asset.stored_path)
        duration = float(asset.metadata.get("duration_seconds", 0))
        if duration <= 0:
            return []
        frames_dir = source.parent / "frames"
        frames_dir.mkdir(exist_ok=True)
        paths: list[Path] = []
        for index in range(count):
            timestamp = duration * (index + 1) / (count + 1)
            destination = frames_dir / f"frame-{index + 1:02d}.jpg"
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-ss", f"{timestamp:.3f}", "-i", str(source),
                    "-frames:v", "1", "-vf", "scale='min(1440,iw)':-2", str(destination),
                ],
                check=True,
                timeout=45,
            )
            self._validate_image(destination)
            paths.append(destination)
        return paths

    def _validate_image(self, path: Path) -> dict[str, object]:
        with Image.open(path) as raw:
            raw.verify()
        with Image.open(path) as raw:
            image = ImageOps.exif_transpose(raw)
            if image.width * image.height > self.settings.max_image_pixels:
                raise ValueError("Image exceeds the configured pixel limit.")
            return {"kind": "image", "width": image.width, "height": image.height}

    def _validate_video(self, path: Path) -> dict[str, object]:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        duration = float(result.stdout.strip())
        if duration <= 0 or duration > self.settings.max_video_seconds:
            raise ValueError(f"Video duration must be between 0 and {self.settings.max_video_seconds} seconds.")
        return {"kind": "video", "duration_seconds": round(duration, 3)}
