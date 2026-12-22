# Changelog

## 0.2.3 - Newer Claude Models

### 🔧 Improvements
* **Sonnet and Opus are now Sonnet 5.6 and Opus 5.6.** If your model option is `sonnet` or `opus`, new chats use the new version on their own. Effort stays at what you set in the options. If you typed a full model id there, that one is kept.
* Claude Code inside the add-on is now 2.1.354 (it was 2.1.330).
* **Some commands that only read now ask first.** Claude Code is stricter about commands it can't fully check ahead of time, such as ones with `$`, brackets or comments in them, so you may see a few more approval cards. "Allow commands in this chat" still covers them. The scheduled health check never runs commands that need approval, so it skips these too.

## 0.2.2 - Approvals You Meant

### 🔧 Improvements
* **Opening a web page or searching the web now asks first.** Anything Claude puts in a page address or a search leaves your house, so a web page or log line that tells Claude to "send this to …" can no longer carry a password out without you seeing it. The card shows the website or the search words. "Allow for this chat" covers one website at a time: allowing home-assistant.io still asks before any other site.
* **Replies can't dress up as the page.** A reply can no longer carry its own styling, forms or page classes, so text Claude read somewhere can't hide or restyle the approval buttons. Pictures in a reply show as a link you can open, so the page never loads an outside address on its own.
* **Only Home Assistant's page can drive the add-on.** Programs running inside the add-on itself can no longer answer approval cards or send messages through it; only the page Home Assistant serves can.
* The phone notification setting only keeps a plain notify service name.
* Your keys stay out of the add-on log when `addon_secrets.json` has a typo.

### 🐞 Fixes
* **Typing can't approve a change by accident.** When an approval card popped up while you were typing, the keyboard jumped to Allow, so the next space or Enter approved it. The card now only takes the keyboard when nothing else has it.
* **Rebooting or shutting down the machine always asks.** Rebooting or shutting down the Home Assistant machine, and stopping or rebuilding Home Assistant, now get their own approval card with a clear warning every time, even after "Allow for this chat", like a restart already did.
* **Settings shows the right version** instead of always saying 0.1.0.

## 0.2.1 - Chats Stay Put

### 🐞 Fixes
* **Chats no longer disappear from the list.** A chat used to drop off the list an hour after you left it, or when the add-on restarted or updated. Nothing was lost: every chat was still saved, and after this update they all show on the list again. Renaming and deleting a chat now stick, too. Chats you deleted before this update weren't really deleted, so they come back as well: delete them again and they're gone for good.
* Claude Code no longer deletes chats older than 30 days. They stay until you delete them. If you've set your own `cleanupPeriodDays` in Claude Code's settings, that's kept.

## 0.2.0 - Quotes and Skills

### 🌟 Features
* **Quote part of a reply.** Select any text in the conversation and tap **Quote**. It sits above your next message so you can ask about that exact line, and it shows as a quote in the chat afterwards. You can add several quotes to one message and remove one with ×.
* **Home Assistant best practices built in.** Claude now has the Home Assistant best-practices skill from homeassistant-ai/skills, the people behind ha-mcp. Before writing or changing automations, scripts, scenes, helpers, templates, blueprints or dashboards, Claude reads it: native triggers and conditions instead of templates, the right helper, the right automation mode, checking what uses an entity before renaming it, and safe backups.
* **Help with ESPHome devices.** Claude now has an ESPHome skill (from poolski/agent-skills) for building your own devices: device YAML for sensors, switches and displays, chip differences between the ESP32 variants and the ESP8266, external components, and fixing boot loops, Wi-Fi drops and failed updates. It finds your device files in `/config/esphome`. You still validate and install from the ESPHome dashboard.

### 🔧 Improvements
* Loading a skill never asks for approval, and it shows in the chat as "Used skill" with the skill's name.
* A chat that starts with a quote is named after your question, not the quoted text.

## 0.1.1 - Health Check Takeover

### 🐞 Fixes
* **Act on the health check in its own chat.** The scheduled health check still only reads. Once you reply in its chat, Claude can make the changes you ask for there, and each one shows the usual approval card. Before, every change in that chat was refused with "This is an unattended health check: read only".

## 0.1.0 - Claude Chat

### 🌟 Features
* **Chat with Claude like the Claude desktop app.** Your chats on the left, a conversation in the middle, Claude's replies streaming in as it writes. Each step Claude takes (reading a file, searching, running a command, asking Home Assistant) folds into a one-line row you can open. Chats are kept across restarts and you can rename, search and delete them.
* **A home screen that reads your Home Assistant.** Cards show today's log errors, unavailable devices, waiting updates and your last backup. Tap one to start a chat about it with the details already attached.
* **Sign in without a terminal.** It uses the `claude_code_oauth_token` in `addon_secrets.json` if you have one. Otherwise use "Sign in with Claude" (open the Claude page, approve, paste the code back), or paste a token or an API key.
* **Approvals you can read.** When Claude wants to edit a file, run a command or call a service, a card shows exactly what will change (a diff for files) with Allow, Allow for this chat, or Deny. Reading never asks. A restart is labeled as one.
* **Configuration check guard.** After Claude edits any YAML file, Home Assistant's configuration check runs and the result goes back to Claude. A restart is blocked while the check fails.
* **Undo each change.** Every file edit gets an "Undo this change" link. Optionally, a backup of your configuration is made before Claude's first edit in a chat (Settings › Safety).
* **@ mentions.** Type @ to pick an entity or area. Its current state goes along with your message.
* **Phone notifications.** Get a push when Claude needs your OK or finishes a long job (Settings › Phone notifications).
* **House memory.** Notes Claude reads in every chat, kept in `/config/CLAUDE.md`. Edit them in Settings, or say "remember …" in a chat.
* **Pictures.** Paste or drop a screenshot into the chat box.
* **Health check.** Claude reviews errors, unavailable devices, failed automations, updates and backups, then sends you a summary. Run it from the home screen, or schedule it daily or weekly.
* **Ask Claude from a dashboard.** Settings builds a button card that opens Claude Chat with a question already typed in.
* **Slash commands.** Type / for Claude Code's commands, such as /compact, plus your own from `/config/.claude/commands`.
* **Usage meter.** Shows how much of your plan's 5-hour limit is used and when it resets.
* **Knows Home Assistant like Claude Terminal does.** The same folders (/config, /addon_configs, /share), the Supervisor and Home Assistant APIs, and the ha-mcp tools. New chats start on Sonnet at high effort; switch model, effort and approval mode from the chat box.
