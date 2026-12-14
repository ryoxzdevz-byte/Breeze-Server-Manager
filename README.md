# Breeze

> Breeze - Server Manager

[![License: CC BY-NC-SA 4.0](https://img.shields.io/badge/License-CC%20BY--NC--SA%204.0-lightgrey)](./LICENSE)

Breeze is a desktop app for creating and managing Minecraft servers on your PC. It was inspired by **Minecraft Server Creator** and grew into its own project: **CraftIP** tunneling, many more server forks, a guided config editor, separate Mods/Plugins/Installed pages, backups and a Discord bot, all sharing one stable CraftIP address. It is not the old project and shares no name, installer or data folder with it.


This repository is the fresh home of Breeze, starting at **v0.4** and now at **v0.5**: one clean first release with the current app, its code and nothing from the old project history.

**Website:** [ryoxzdevz-byte.github.io/Breeze-web](https://ryoxzdevz-byte.github.io/Breeze-web/) — downloads, the latest release and a live anonymous count of online servers and players.

> Breeze is actively developed. If you find a bug, please open an issue with logs and reproduction steps.

## Screenshots

| Dashboard | New server | Server overview | Config editor |
|---|---|---|---|
| ![Dashboard](assets/screenshots/dashboard.png) | ![New server](assets/screenshots/new-server.png) | ![Server overview](assets/screenshots/server.png) | ![Config editor](assets/screenshots/editor.png) |

## What's new in v0.5

- **Create server, step by step** - a four-step wizard: name and RAM, then the software and version, then CraftIP, then one review page with the EULA and the Create button. Back and the close X are always there.
- **One calm palette** - black and graphite surfaces, white primary buttons, crisp Poppins labels and monospaced numbers for addresses, versions and live telemetry. No blue anywhere.
- **Server cards at a glance** - the name, fork, version, RAM, real state and only the actions that make sense right now.
- **Buttons that match the state** - a stopped server offers only Start, a running one makes Stop the main button with Restart next to it, and Starting… or Stopping… shows while the server changes state.
- **A clearer mark** - the transparent penguin replaces the old rack logo and squared icon in the app and on the website, with the Breeze icon and name in Windows shortcuts and the taskbar.
- **A rebuilt website** - the same palette on the web, with interface previews you can click, a Prima vs Breeze slider and an interactive feature grid.
- **Fully Breeze** - packages, the installer, the data folder and the `breeze` command use the new name.
- **A live website** - the new [Breeze site](https://ryoxzdevz-byte.github.io/Breeze-web/) tracks the latest GitHub release and shows an anonymous count of online servers and players. The app sends only a tiny heartbeat: a random install id, how many servers are running, how many players are online and the app version.
- **Add mods and plugins from a file** - pick a jar you already have and Breeze reads its metadata, identifies it on Modrinth and CurseForge, and installs the required dependencies it finds in either catalog.
- **Live Stats is tighter** - the `LIVE STATS` label sits right above its tiles, with no empty band above or below it.
- **Mods and Plugins load much faster** - catalog requests reuse connections, answers are cached in memory for a few minutes, and update checks for installed add-ons run as one parallel batch instead of one request per row.
- **Player faces are fixed** - offline-mode players are resolved by name (their v3 UUID has no Crafatar face), and every downloaded skin is cached on disk so it stays after the first load.
- **Discord controls follow the server live** - `Stopped`, `Starting`, `Online` and `Stopping` are reflected in `/info`, and Start/Stop/Restart enable only when they can actually work.
- **Bots ready at login** - the installer registers the background start entry, so Discord bots can come online when Windows starts, even before Breeze is opened for the first time.
- **Config editing is friendly** - switches for booleans, sliders and steppers for numbers, dropdowns for choices, and a real plain-language explanation with default and safe range for every setting.
- **A calmer, modern shell** - the navigation rail sits on the left, dashboard cards start higher, and the app follows the Breeze website: graphite surfaces, hairline borders, quiet typography, flat panels and no side accent lines on buttons, cards or server indicators.
- **App Settings redesigned** - a sectioned two-pane sheet with quick access to the changelog, app logs and the desktop shortcut.

## What Breeze can do

Breeze covers the common workflow of a hosted Minecraft panel, but running locally on your machine:

- **Create and manage multiple servers** - Vanilla, Paper, Purpur, Pufferfish, Leaves, Folia, Spigot, CraftBukkit, Fabric, Forge, NeoForge, Quilt, Mohist, and Magma.
- **Live console & controls** - start/stop/restart, send commands, view live output, command suggestions/autocomplete.
- **Guided configuration** - edit important server settings in a friendly grouped editor; advanced `server.properties` and fork-specific files remain available.
- **Mods & Plugins** - browse Modrinth and the CurseForge mirror, filtered by Minecraft version and server type, install safely, add a local jar and let Breeze resolve its requirements from both catalogs, and search/manage installed modifications in one list.
- **Players & whitelist** - view online/offline players with their skins, whitelist/OP/ban actions, and player management tools.
- **Backups & restore** - manual/automatic backups, restore, export/import server archives.
- **CraftIP tunnel** - give a server a stable CraftIP address, with relay settings and automatic tunnel management while the server is running.
- **Discord bot integration (DM-only)** - optional per-server bot token stored encrypted on your PC. The bot is not added to Discord servers: you message it privately and use `/info` in that private conversation.
- **Stats & diagnostics** - resource usage history, TPS/MSPT visibility for every server type, logs, and config auto-fix helpers.
- **Desktop convenience** - tray/background behavior, Windows autostart option, update checks, and installer updates.

## How it works

1. **Create a server**: pick a server type, Minecraft version, and name. Breeze downloads/prepares the required server files.
2. **Configure**: use Guided Config for common settings, or Configuration for raw/fork-specific files.
3. **Run**: start the server from the overview. Breeze monitors process state, console output, players, and stats.
4. **Extend**: install compatible mods/plugins from Modrinth or CurseForge, or add a local jar and let Breeze identify it and install what it requires. Installs are verified and deferred safely when files are locked by a running server.
5. **Protect**: create backups before risky changes; restore or export when needed.
6. **Share**: enable CraftIP to expose the running server through a CraftIP address/relay. Discord control is DM-only (see the tutorial below).

## Installation (Windows)

1. Download the latest `breeze-setup-<version>.exe` from [GitHub Releases](https://github.com/ryoxzdevz-byte/Breeze-Server-Manager/releases/latest).
2. Run the installer. It includes a private Python runtime and does not require admin rights.
3. Install Java separately if needed for the Minecraft server type/version you want to run.
4. Launch Breeze from Start Menu/Desktop.

Breeze can check for updates from this repository and install release updates. You can also trigger updates from **App Settings**.

## Run from source

Requires **Python 3.12+** and **Java** (for running Minecraft servers).

```bash
git clone https://github.com/ryoxzdevz-byte/Breeze-Server-Manager.git
cd Breeze-Server-Manager
python -m venv .venv
# Windows
.venv\Scripts\activate
pip install -e .
breeze
```

Alternative launcher:

```bash
python scripts/start.py
# debug logs
python scripts/start.py --debug
```

## Tutorials

### Configure the Discord bot in Breeze

The bot is **DM-only**: you message it privately and use `/info` in that private conversation. You do **not** invite it to a Discord server, and it does not respond in server channels.

1. Open your server in Breeze.
2. Go to **Server Settings** > **Breeze Integration**.
3. Paste your **Discord Bot Token** in the Discord bot token field.
4. Click the **checkmark** button. Breeze stores the token encrypted on this PC and starts the bot immediately, so the status line can turn online without pressing Save.
5. To change the token later, click the **pencil** button, edit it, then confirm with the checkmark. The bot reloads with the new token.
6. Saving the token creates a random **4-digit control password**. It is shown next to the token; click the pencil to type a new value (for example `6767`) and the checkmark to save it.

> The line under the token shows whether the bot is connecting, online or offline, with a short reason when Discord rejects the token. The bot runs while Breeze is running. If you want it available whenever your PC is on, enable **Start Breeze when I log in** in App Settings and keep Breeze running in the background/tray.

### Discord `/info` and server controls

- `/info` is public: it shows the server name with its colored MOTD, status, IP/address, version, players online (`n/max`) and whether the host is available or offline.
- The status follows the real server state: `Stopped`, `Starting`, `Online` or `Stopping`. When a CraftIP address is available, `/info` shows that address instead of the normal server address.
- The Start, Stop and Restart buttons ask for the **4-digit control password** before they run. The password is stored encrypted with the token and can be changed at any time from Server Settings.
- Buttons follow the server state live: while the server is starting, Start and Restart are disabled and Stop becomes available; once the server is online, Stop and Restart are enabled.
- The message updates automatically when the server state or the online players change. When the host shuts the PC down before Breeze exits, the bot marks the host offline; on the next start it marks the host available again.
- While the host is actually playing on the server, `/info` may include a temporary in-game screenshot. The image is uploaded to Discord and then deleted from the PC immediately.

### TPS and tick stats on every server type

Breeze translates the `/tps` and `/tick` shortcuts before sending them to the console:

- Paper, Purpur, Spigot, Pufferfish, Leaves, Folia and CraftBukkit keep their native `tps`.
- Forge, Mohist and Magma receive `forge tps`.
- NeoForge receives `neoforge tps`.
- Vanilla receives `tick query` for `/tick`.
- Other forks fall back to `spark tps`.

Breeze also polls TPS in the background every 30 seconds while a server is running. Those automatic replies are parsed into the **TPS** and **Tick** tiles in Live Stats but are kept out of the console; manual `/tps` and `/tick` commands still appear normally.

### Create a Discord bot token (Discord Developer Portal)

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications).
2. Click **New Application**, give it a name, and create it.
3. Open **Bot** in the left sidebar.
4. Click **Reset Token** / **Copy Token** and copy the bot token. Treat it like a password.
5. Open **Installation** and enable **User Install** (installation context for your Discord account). Do not enable **Guild Install**: the bot must not be added to a server.
6. Use the install link shown there to install the app to your account, with the `applications.commands` scope.
7. Paste the token into Breeze **Server Settings** and confirm it with the checkmark.
8. In Discord, open the bot's profile and send it a private message. Use `/info` there.

The bot only needs the default intents; do not enable privileged intents for this setup. If `/info` does not appear:

- Make sure the app was installed to **your account** with the `applications.commands` scope (User Install), not to a server.
- Check the status line under the token field. If it says the token was rejected, copy the token again from **Bot > Reset Token**.
- Command propagation can take a few minutes. Restart Breeze once if the status is online but the command is still missing.

### Use CraftIP

1. Start your Minecraft server in Breeze.
2. Enable **CraftIP tunnel** in Server Settings / CraftIP options.
3. Use the CraftIP address shown in the server overview.
4. Make sure the Minecraft server is running and in online mode as required by your setup; CraftIP connects when the server is available.

## Project structure

- `src/breeze/` - desktop GUI (PySide6/Qt), pages, widgets, translations, settings, update flow.
- `src/breeze_core/` - vendored/extended server-management library (imported as `breeze_core`).
- `src/breeze/core/craftip/` - CraftIP protocol/tunnel integration.
- `installer/` - Windows installer build scripts.
- `tests/` - automated tests.

## License & attribution

Breeze includes the ideas and builds on work from multiple projects. You must follow the applicable licenses.

### Minecraft Server Creator

- Upstream project: [ddavidel/minecraft-server-creator](https://github.com/ddavidel/minecraft-server-creator)
- License: **Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)**
- License text: https://creativecommons.org/licenses/by-nc-sa/4.0/
- Local license file: [LICENSE](./LICENSE)

Breeze preserves the attribution of the Minecraft Server Creator project and is distributed under the CC BY-NC-SA 4.0 licensing terms applicable to this derived work. If you share or adapt this project, follow CC BY-NC-SA 4.0 requirements: give appropriate credit, indicate changes, do not use it for commercial purposes, and distribute adaptations under the same license.

### CraftIP

- CraftIP: https://craftip.net/
- The CraftIP integration in this repository includes an interoperable implementation of the CraftIP v1 tunnel protocol.
- CraftIP protocol modules are marked with `SPDX-License-Identifier: AGPL-3.0-only` and are licensed under **GNU Affero General Public License v3.0 only (AGPL-3.0-only)**.
- AGPL license text: https://www.gnu.org/licenses/agpl-3.0.html

See [NOTICE.md](./NOTICE.md) for the project notice and attribution summary. When modifying/distributing AGPL-covered CraftIP protocol modules, comply with AGPL-3.0-only obligations for those modules.

### Third-party dependencies and content

- Python/Qt/dependency packages keep their own licenses.
- Mods/plugins downloaded from Modrinth or CurseForge keep their own upstream licenses and attributions.

## Privacy

Breeze is local-first: your servers, settings, worlds and logs stay on your PC. While the app runs it publishes one small anonymous heartbeat so the [Breeze website](https://ryoxzdevz-byte.github.io/Breeze-web/) can show how many servers are online:

```json
{ "id": "<random install id>", "servers": 2, "players": 5, "v": "0.5" }
```

That is the whole payload: a random install id, the number of running servers, the number of online players and the app version. There is no account, no server name, no IP address, no server file and no world data. The heartbeat is sent at most every 6 minutes while Breeze is running, and it is never used to identify you.

Breeze contacts GitHub for updates, Mojang/PaperMC for server files, and Modrinth/CurseForge/CraftIP relays only when you use those features. Breeze 0.5 no longer sends usage events to a third-party collector, and events queued by older builds are discarded instead of being sent.

