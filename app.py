from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from flask import Flask, flash, redirect, render_template_string, request, send_from_directory, url_for
from werkzeug.utils import secure_filename

SERVER_DIR = Path(os.environ.get("BEDROCK_SERVER_DIR", "/home/crafty/crafty-4/servers/4e9cbc95-47f0-4ada-940b-453e5d8f8ccd"))
HOST = os.environ.get("FLASK_HOST", "0.0.0.0")
PORT = int(os.environ.get("FLASK_PORT", "4020"))
MANAGER_DIR = SERVER_DIR / "mod_manager"
UPLOAD_DIR = MANAGER_DIR / "uploads"
DISABLED_DIR = MANAGER_DIR / "disabled"
CATALOG_FILE = MANAGER_DIR / "catalog.json"
ALLOWED_SUFFIXES = {".zip", ".mcpack", ".mcaddon"}
LOG_CANDIDATES = ["logs/latest.log", "bedrock_server.log", "server.log", "latest.log"]

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "change-this-secret-in-production")

TEMPLATE = """
<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Bedrock Mod Manager</title>
  <style>
    body{font-family:Arial,sans-serif;margin:2rem;background:#111;color:#eee} a{color:#9bd}
    .card{background:#1d1d1d;border:1px solid #333;border-radius:8px;padding:1rem;margin:1rem 0}
    button,input[type=file]{padding:.5rem;margin:.25rem}.enabled{color:#7ee787}.disabled{color:#ffa657}.danger{color:#ff7b72}
    pre{white-space:pre-wrap;background:#080808;padding:1rem;border-radius:6px;overflow:auto}.flash{background:#253;padding:.7rem;border-radius:6px}
    table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid #333;padding:.5rem;text-align:left}
  </style>
</head>
<body>
  <h1>Bedrock Mod & Ressourcenpaket Manager</h1>
  {% for message in get_flashed_messages() %}<p class="flash">{{ message }}</p>{% endfor %}
  <section class="card">
    <h2>Paket hochladen</h2>
    <form action="{{ url_for('upload') }}" method="post" enctype="multipart/form-data">
      <input type="file" name="package" accept=".zip,.mcpack,.mcaddon" required>
      <button type="submit">Hochladen & installieren</button>
    </form>
    <p>Unterstützt ZIP, MCPACK und MCADDON. Der Server muss nach Änderungen in Crafty neu gestartet werden.</p>
  </section>
  <section class="card">
    <h2>Installierte und deaktivierte Pakete</h2>
    <table><tr><th>Name</th><th>Typ</th><th>Status</th><th>UUID</th><th>Aktionen</th></tr>
    {% for pack in packs %}
      <tr><td>{{ pack.name }}</td><td>{{ pack.kind }}</td><td class="{{ pack.status }}">{{ pack.status }}</td><td>{{ pack.uuid }}</td>
      <td>
        {% if pack.status == 'enabled' %}
          <form style="display:inline" method="post" action="{{ url_for('disable', pack_id=pack.id) }}"><button>Aus</button></form>
        {% else %}
          <form style="display:inline" method="post" action="{{ url_for('enable', pack_id=pack.id) }}"><button>An</button></form>
        {% endif %}
        <form style="display:inline" method="post" action="{{ url_for('uninstall', pack_id=pack.id) }}"><button>Deinstallieren</button></form>
        <form style="display:inline" method="post" action="{{ url_for('delete_data', pack_id=pack.id) }}" onsubmit="return confirm('Paketdaten wirklich löschen?')"><button class="danger">Daten löschen</button></form>
      </td></tr>
    {% else %}<tr><td colspan="5">Noch keine Pakete verwaltet.</td></tr>{% endfor %}</table>
  </section>
  <section class="card"><h2>Konsolenanalyse</h2>
  {% for issue in issues %}<h3>{{ issue.pack_name }}</h3><pre>{{ issue.message }}</pre><p><b>Vorschlag:</b> {{ issue.advice }}</p>{% else %}<p>Keine modbezogenen Fehler in bekannten Logdateien gefunden.</p>{% endfor %}</section>
</body></html>
"""

@dataclass
class Pack:
    id: str
    name: str
    kind: str
    uuid: str
    version: list[int]
    status: str
    path: str
    original_file: str
    installed_at: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Pack":
        return cls(**data)

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def ensure_dirs() -> None:
    for directory in [MANAGER_DIR, UPLOAD_DIR, DISABLED_DIR, SERVER_DIR / "behavior_packs", SERVER_DIR / "resource_packs"]:
        directory.mkdir(parents=True, exist_ok=True)


def load_catalog() -> list[Pack]:
    ensure_dirs()
    if not CATALOG_FILE.exists():
        return []
    return [Pack.from_dict(item) for item in json.loads(CATALOG_FILE.read_text(encoding="utf-8"))]


def save_catalog(packs: list[Pack]) -> None:
    ensure_dirs()
    CATALOG_FILE.write_text(json.dumps([p.to_dict() for p in packs], indent=2), encoding="utf-8")


def world_dir() -> Path:
    props = SERVER_DIR / "server.properties"
    level_name = "Bedrock level"
    if props.exists():
        for line in props.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("level-name="):
                level_name = line.split("=", 1)[1].strip() or level_name
    path = SERVER_DIR / "worlds" / level_name
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def find_manifest(root: Path) -> Path:
    manifests = list(root.rglob("manifest.json"))
    if not manifests:
        raise ValueError("Kein manifest.json gefunden.")
    return manifests[0]


def classify_pack(manifest: dict[str, Any]) -> str:
    modules = manifest.get("modules", [])
    if any(m.get("type") in {"data", "script"} for m in modules):
        return "behavior"
    return "resource"


def install_extracted_pack(extracted_root: Path, original_file: str) -> Pack:
    manifest_path = find_manifest(extracted_root)
    pack_root = manifest_path.parent
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    header = manifest.get("header", {})
    kind = classify_pack(manifest)
    name = header.get("name") or pack_root.name
    uuid = header.get("uuid")
    version = header.get("version", [1, 0, 0])
    if not uuid:
        raise ValueError(f"{name}: Manifest enthält keine header.uuid.")
    target_parent = SERVER_DIR / ("behavior_packs" if kind == "behavior" else "resource_packs")
    target = target_parent / secure_filename(f"{name}_{uuid}")
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(pack_root, target)
    pack = Pack(str(uuid4()), name, kind, uuid, version, "enabled", str(target), original_file, datetime.now(timezone.utc).isoformat())
    update_world_entry(pack, True)
    return pack


def update_world_entry(pack: Pack, enable: bool) -> None:
    filename = "world_behavior_packs.json" if pack.kind == "behavior" else "world_resource_packs.json"
    path = world_dir() / filename
    entries = [e for e in read_json(path, []) if e.get("pack_id") != pack.uuid]
    if enable:
        entries.append({"pack_id": pack.uuid, "version": pack.version})
    write_json(path, entries)


def extract_upload(file_path: Path) -> list[Pack]:
    packs: list[Pack] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        with zipfile.ZipFile(file_path) as zf:
            zf.extractall(tmp_path)
        manifests = list(tmp_path.rglob("manifest.json"))
        roots = {m.parent for m in manifests}
        if not roots:
            raise ValueError("Upload enthält kein Bedrock manifest.json.")
        for root in roots:
            packs.append(install_extracted_pack(root, file_path.name))
    return packs


def find_pack(pack_id: str, packs: list[Pack]) -> Pack:
    for pack in packs:
        if pack.id == pack_id:
            return pack
    raise KeyError("Paket nicht gefunden.")


def disable_pack(pack: Pack) -> None:
    if pack.status == "disabled":
        return
    update_world_entry(pack, False)
    src = Path(pack.path)
    dst = DISABLED_DIR / src.name
    if dst.exists():
        shutil.rmtree(dst)
    if src.exists():
        shutil.move(str(src), str(dst))
    pack.path = str(dst)
    pack.status = "disabled"


def enable_pack(pack: Pack) -> None:
    if pack.status == "enabled":
        return
    src = Path(pack.path)
    parent = SERVER_DIR / ("behavior_packs" if pack.kind == "behavior" else "resource_packs")
    dst = parent / src.name
    if dst.exists():
        shutil.rmtree(dst)
    if src.exists():
        shutil.move(str(src), str(dst))
    pack.path = str(dst)
    pack.status = "enabled"
    update_world_entry(pack, True)


def delete_pack_files(pack: Pack) -> None:
    update_world_entry(pack, False)
    path = Path(pack.path)
    if path.exists():
        shutil.rmtree(path)


def analyze_logs(packs: list[Pack]) -> list[dict[str, str]]:
    log_text = ""
    for candidate in LOG_CANDIDATES:
        path = SERVER_DIR / candidate
        if path.exists():
            log_text += "\n" + path.read_text(encoding="utf-8", errors="ignore")[-50000:]
    issues = []
    error_lines = [line for line in log_text.splitlines() if re.search(r"error|exception|failed|warning", line, re.I)]
    for pack in packs:
        matches = [line for line in error_lines if pack.uuid in line or pack.name.lower() in line.lower()]
        if matches:
            advice = "Prüfe, ob das Paket zur aktuellen Bedrock-Version passt, Abhängigkeiten fehlen oder experimentelle Features im world-Setup aktiviert werden müssen. Testweise deaktivieren und Server neu starten."
            if any("dependency" in m.lower() for m in matches):
                advice = "Mindestens eine Abhängigkeit fehlt oder hat die falsche Version. Installiere das benötigte Add-on/Ressourcenpaket zuerst."
            elif any("script" in m.lower() for m in matches):
                advice = "Script-API-Fehler: Bedrock-Version, experimentelle Script-Features und Add-on-Version abgleichen."
            issues.append({"pack_name": pack.name, "message": "\n".join(matches[-12:]), "advice": advice})
    return issues


@app.get("/")
def index():
    packs = load_catalog()
    return render_template_string(TEMPLATE, packs=packs, issues=analyze_logs(packs))


@app.post("/upload")
def upload():
    ensure_dirs()
    uploaded = request.files.get("package")
    if not uploaded or not uploaded.filename:
        flash("Keine Datei ausgewählt.")
        return redirect(url_for("index"))
    suffix = Path(uploaded.filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        flash("Nur ZIP, MCPACK oder MCADDON sind erlaubt.")
        return redirect(url_for("index"))
    filename = secure_filename(uploaded.filename)
    saved = UPLOAD_DIR / filename
    uploaded.save(saved)
    packs = load_catalog()
    try:
        installed = extract_upload(saved)
        packs.extend(installed)
        save_catalog(packs)
        flash(f"{len(installed)} Paket(e) installiert.")
    except (ValueError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        flash(f"Upload fehlgeschlagen: {exc}")
    return redirect(url_for("index"))


def mutate_pack(pack_id: str, action) -> None:
    packs = load_catalog()
    pack = find_pack(pack_id, packs)
    action(pack)
    save_catalog(packs)


@app.post("/disable/<pack_id>")
def disable(pack_id: str):
    mutate_pack(pack_id, disable_pack)
    flash("Paket deaktiviert.")
    return redirect(url_for("index"))


@app.post("/enable/<pack_id>")
def enable(pack_id: str):
    mutate_pack(pack_id, enable_pack)
    flash("Paket aktiviert.")
    return redirect(url_for("index"))


@app.post("/uninstall/<pack_id>")
def uninstall(pack_id: str):
    packs = load_catalog()
    pack = find_pack(pack_id, packs)
    delete_pack_files(pack)
    packs = [p for p in packs if p.id != pack_id]
    save_catalog(packs)
    flash("Paket deinstalliert.")
    return redirect(url_for("index"))


@app.post("/delete-data/<pack_id>")
def delete_data(pack_id: str):
    packs = load_catalog()
    pack = find_pack(pack_id, packs)
    delete_pack_files(pack)
    packs = [p for p in packs if p.id != pack_id]
    save_catalog(packs)
    flash("Paketdateien und Managerdaten gelöscht. Welt-/Scoreboard-Daten müssen ggf. manuell bereinigt werden.")
    return redirect(url_for("index"))


@app.get("/uploads/<path:name>")
def uploaded_file(name: str):
    return send_from_directory(UPLOAD_DIR, name)


if __name__ == "__main__":
    ensure_dirs()
    app.run(host=HOST, port=PORT)
