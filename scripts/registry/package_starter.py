"""Build the deterministic catalog embedded in standalone release binaries."""
from pathlib import Path
import json
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[2]
SKILLS = {"universal-ai-skills", "test-driven-development", "systematic-debugging", "vercel-cli", "check-auth"}
manifest = json.loads((ROOT / "manifest.json").read_text())
entries = []
for section in ("core_skills", "library_skills"):
    manifest[section] = [s for s in manifest[section] if s["name"] in SKILLS]
    entries.extend(manifest[section])
assert {s["name"] for s in entries} == SKILLS
manifest["total_skills"] = len(entries)
manifest["alias_count"] = sum(len(s.get("aliases", [])) for s in entries)
files = {"manifest.json": json.dumps(manifest, separators=(",", ":")).encode()}
for entry in entries:
    folder = ROOT / entry["directory"]
    for file in sorted(folder.rglob("*")):
        if file.is_file() and not file.is_symlink():
            files[file.relative_to(ROOT).as_posix()] = file.read_bytes()
with ZipFile(ROOT / "skill-router-cli/internal/platform/starter.zip", "w") as output:
    for name, content in sorted(files.items()):
        output.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
