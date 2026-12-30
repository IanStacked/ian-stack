# Ian's setup

What Ian's own computer runs from, so it is always the real one. It is made for one person: most people are better off with the [starter](../../README.md#set-it-up), and taking single things from here.

## Copy it

1. [Set up Ian Stack](../../README.md#set-it-up). That makes `~/my-config`.
2. In this repo's folder, copy this folder over it. This replaces the list you have there:
   ```
   cp -r configs/ian/. ~/my-config/
   ```
3. In `~/my-config/add-ons.txt`, delete the lines that only work for Ian:
   - `canvas-key` renews a key for his university's Canvas.
   - `project-down` watches his websites.
   - `still-alive` reports to his healthchecks.io.
   - `second-claude-account`, unless you have two.
4. Read `~/my-config/add-ons/working-with-ian/page.md`. Every chat starts with it and does what it says. Put your own name in, and change what isn't true for you.
5. Bring your own accounts:
   - `keys` needs [Bitwarden Secrets Manager](../../tools/keys/README.md#set-it-up). Or delete its line, and the line about it at the end of the page.
   - `phone` needs [a Telegram bot](../../ADD-ONS.md#intake-and-the-phone). Or delete its line.
6. Decide which chats stay out of the saved ones, because saving starts at install. Ian leaves out the plain Claude, ChatGPT and Gemini:
   ```
   mkdir -p ~/.config/shared-memory
   printf '%s\n' t3:claudeAgent t3:codex t3:antigravity >> ~/.config/shared-memory/leave-out
   ```
7. Run `./install ~/my-config`. Every check should say `ok`.
8. Sign in to Gemini once more, in T3 Code under Settings → Providers, because this gives Ian Stack a Gemini of its own. If you kept `second-claude-account`, also sign that account in: `CLAUDE_CONFIG_DIR=~/.claude-b claude`.

## What Ian does by hand

- **T3 Code's version.** He is on the nightly one, and updates it himself. `t3 update --channel nightly` gets it.
- **Chats never settle by themselves.** That is in T3 Code's settings.
- **The plain Claude, ChatGPT and Gemini are named Naked,** in T3 Code under Settings → Providers. They are for chats that nothing here touches. His Naked Claude also leaves out his own `CLAUDE.md`, settings and MCP servers, with these launch arguments and a file `naked.json` that he made:
  ```
  --setting-sources project,local --settings /home/YOU/.config/t3-setups/naked.json --strict-mcp-config
  ```
  ```json
  {"cleanupPeriodDays": 3650, "claudeMdExcludes": ["/home/YOU/.claude/**"], "autoMemoryEnabled": false}
  ```
- **A weekly look at all of this,** as a scheduled task in T3 Code on Sundays at 09:00. It is told to do what [weekly-look.md](weekly-look.md) says.

His backups also go to a second drive and another computer. [Backups](../../tools/backups/README.md) says how to add those.

Keys, sign-ins and saved chats are in none of this.
