import json
import zipfile
from io import BytesIO
from pathlib import Path


import app as bedrock_app


def configure_tmp_server(monkeypatch, tmp_path):
    monkeypatch.setattr(bedrock_app, "SERVER_DIR", tmp_path)
    monkeypatch.setattr(bedrock_app, "MANAGER_DIR", tmp_path / "mod_manager")
    monkeypatch.setattr(bedrock_app, "UPLOAD_DIR", tmp_path / "mod_manager" / "uploads")
    monkeypatch.setattr(bedrock_app, "DISABLED_DIR", tmp_path / "mod_manager" / "disabled")
    monkeypatch.setattr(bedrock_app, "CATALOG_FILE", tmp_path / "mod_manager" / "catalog.json")
    bedrock_app.ensure_dirs()
    (tmp_path / "server.properties").write_text("level-name=TestWorld\n", encoding="utf-8")


def make_pack(tmp_path: Path, name="Demo Pack", kind="behavior", uuid="12345678-1234-1234-1234-123456789abc") -> Path:
    pack_dir = tmp_path / "source" / "pack"
    pack_dir.mkdir(parents=True)
    module_type = "data" if kind == "behavior" else "resources"
    manifest = {"format_version": 2, "header": {"name": name, "uuid": uuid, "version": [1, 2, 3]}, "modules": [{"type": module_type, "uuid": "87654321-4321-4321-4321-cba987654321", "version": [1, 0, 0]}]}
    (pack_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    archive = tmp_path / "pack.mcpack"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(pack_dir / "manifest.json", "manifest.json")
    return archive


def test_extract_upload_installs_and_enables_behavior_pack(monkeypatch, tmp_path):
    configure_tmp_server(monkeypatch, tmp_path)
    archive = make_pack(tmp_path)
    packs = bedrock_app.extract_upload(archive)
    assert len(packs) == 1
    pack = packs[0]
    assert pack.kind == "behavior"
    assert Path(pack.path).exists()
    entries = json.loads((tmp_path / "worlds" / "TestWorld" / "world_behavior_packs.json").read_text(encoding="utf-8"))
    assert entries == [{"pack_id": pack.uuid, "version": [1, 2, 3]}]


def test_disable_and_enable_preserves_catalog_and_moves_files(monkeypatch, tmp_path):
    configure_tmp_server(monkeypatch, tmp_path)
    pack = bedrock_app.extract_upload(make_pack(tmp_path))[0]
    bedrock_app.disable_pack(pack)
    assert pack.status == "disabled"
    assert "disabled" in pack.path
    assert Path(pack.path).exists()
    bedrock_app.enable_pack(pack)
    assert pack.status == "enabled"
    assert "behavior_packs" in pack.path
    assert Path(pack.path).exists()


def test_analyze_logs_maps_errors_to_pack(monkeypatch, tmp_path):
    configure_tmp_server(monkeypatch, tmp_path)
    pack = bedrock_app.Pack("id", "Explosive Addon", "behavior", "pack-uuid", [1, 0, 0], "enabled", "path", "file", "now")
    (tmp_path / "bedrock_server.log").write_text("ERROR Script failed in Explosive Addon: missing dependency\n", encoding="utf-8")
    issues = bedrock_app.analyze_logs([pack])
    assert issues[0]["pack_name"] == "Explosive Addon"
    assert "Abhängigkeit" in issues[0]["advice"]


def test_invalid_extension_is_rejected(monkeypatch, tmp_path):
    configure_tmp_server(monkeypatch, tmp_path)
    client = bedrock_app.app.test_client()
    response = client.post("/upload", data={"package": (BytesIO(b"nope"), "x.txt")}, content_type="multipart/form-data")
    assert response.status_code == 302
    assert not list((tmp_path / "behavior_packs").iterdir())
