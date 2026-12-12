# Notices and licensing

**Breeze** was inspired by **Minecraft Server Creator** by ddavidel and grew
into its own project: it keeps the idea of a friendly Qt server manager and adds
online-host features such as CraftIP tunnels, additional server forks, a guided
config editor, separate Mods, Plugins and Installed pages, backups and a
Discord bot. Breeze is not the original project and does not share its name,
installer or data folder.

## Minecraft Server Creator

- Project: https://github.com/ddavidel/minecraft-server-creator
- License: **Creative Commons Attribution-NonCommercial-ShareAlike 4.0
  International (CC BY-NC-SA 4.0)**
- License text: https://creativecommons.org/licenses/by-nc-sa/4.0/

The original project inspired Breeze's interface and server tools. Breeze adds
its own forks, CraftIP options, config guidance, the separate Mods, Plugins and
Installed pages, backups, the Discord bot and the website; those additions are
part of Breeze, not of Minecraft Server Creator.

## CraftIP

The CraftIP integration is an interoperable implementation of the CraftIP v1
tunnel protocol (Ed25519 server identity, challenge authentication and framed
Minecraft traffic).

- Protocol implementation license: **GNU Affero General Public License v3.0
  only (AGPL-3.0-only)**
- License text: https://www.gnu.org/licenses/agpl-3.0.html

The CraftIP protocol modules are marked with
`SPDX-License-Identifier: AGPL-3.0-only`.

## Modrinth

The Mods and Plugins sections search the public Modrinth API and download
projects chosen by the user. The Installed section lists local files and queues
their removal until the server restarts or stops. Each plugin or mod keeps its
own license and attribution.

## Third-party dependencies

Third-party Python and Qt dependencies keep their own licenses; see their
respective distributions.

## Fonts

Breeze bundles **Poppins** (SIL Open Font License 1.1) under
`src/breeze/static/fonts/`; the full license text ships with it as `OFL.txt`.
Poppins is by the Indian Type Foundry and contributors:
https://github.com/itfoundry/Poppins
