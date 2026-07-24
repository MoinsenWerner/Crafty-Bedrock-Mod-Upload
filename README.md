# Crafty Bedrock Mod Upload

Flask-Weboberfläche zur Verwaltung von Minecraft-Bedrock-Add-ons auf einem von Crafty verwalteten Server.

## Funktionen

- Läuft standardmäßig auf `0.0.0.0:4020`.
- Upload von `.zip`, `.mcpack` und `.mcaddon` Dateien.
- Automatische Installation in `behavior_packs` oder `resource_packs` anhand der `manifest.json`.
- Automatisches Aktivieren in der Welt über `world_behavior_packs.json` bzw. `world_resource_packs.json`.
- Pakete deaktivieren, reaktivieren, deinstallieren und Managerdaten löschen.
- Einfache Konsolenanalyse bekannter Logdateien mit Zuordnung von Fehlern zu verwalteten Paketen.

## Installation

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Der Serverpfad ist standardmäßig `/home/crafty/crafty-4/servers/4e9cbc95-47f0-4ada-940b-453e5d8f8ccd`. Er kann überschrieben werden:

```bash
BEDROCK_SERVER_DIR=/pfad/zum/server FLASK_HOST=0.0.0.0 FLASK_PORT=4020 python app.py
```

Nach dem Aktivieren, Deaktivieren oder Entfernen von Paketen sollte der Bedrock-Server in Crafty neu gestartet werden.

## Systemd-Beispiel

```ini
[Unit]
Description=Crafty Bedrock Mod Upload
After=network.target

[Service]
WorkingDirectory=/opt/Crafty-Bedrock-Mod-Upload
Environment=BEDROCK_SERVER_DIR=/home/crafty/crafty-4/servers/4e9cbc95-47f0-4ada-940b-453e5d8f8ccd
ExecStart=/opt/Crafty-Bedrock-Mod-Upload/.venv/bin/python app.py
Restart=always
User=crafty

[Install]
WantedBy=multi-user.target
```
