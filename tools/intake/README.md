# Intake

Opens a chat when something breaks: a site is down, a backup is late, an error shows up. The agent in that chat looks for the cause, so an answer or a fix is waiting when you come in. One problem opens one chat and sends one line to your phone, and one more line when it is over. Repeats don't send more.

It works with T3 Code, on Linux (with systemd) and macOS. On Windows, use it inside WSL, which is Linux.

## Add your own wake

A wake is a program that prints what is wrong right now. Any language works. This is a whole one, in `~/.config/intake/wakes/disk-full`:

```sh
#!/bin/sh
used=$(df -P ~ | awk 'NR == 2 { print $5 + 0 }')
if [ "$used" -lt 90 ]; then
  echo '[]'
else
  echo '[{"id": "disk", "project": "~/code/server", "title": "The disk is almost full", "text": "'"$used"'% is used."}]'
fi
```

Make it executable with `chmod +x` and it is on from the next minute. `chmod -x` turns it off.

It prints a JSON list, `[]` when all is well. Each problem in it has four texts:

| Key | What it is |
| --- | --- |
| `id` | Tells this problem from the wake's others. Keep it the same for as long as the problem lasts |
| `project` | The folder the chat opens in. It must exist |
| `title` | One line, for the chat's name and the phone |
| `text` | What is known about it. It can be empty |

A wake doesn't have to remember anything or know what was already reported. Print everything that is wrong now, every time.

Two examples are in `examples/wakes`. They are off until you put them in `~/.config/intake/wakes`:

- `site-down`: a list of addresses. Anything but a good answer is a problem. Copy it and change the list at the top.
- `backups-late`: asks [backups](https://github.com/IanStacked/backups) for its status. Link it with `ln -s "$PWD/examples/wakes/backups-late" ~/.config/intake/wakes/`, and it finds a `backups` folder next to this one, or in `~/code`. If yours is somewhere else, copy the file and write the path in it. `BACKUPS_BIN` can name it too, but the timer doesn't see what you set in your shell.

## How it works

1. Every minute, Intake runs all wakes at the same time and stops any that takes over 30 seconds.
2. A problem counts once two runs in a row report it, so a blip opens nothing.
3. Then the phone gets one line, and a chat opens in the problem's project. Neither waits for the other.
4. Each wake has one chat per project. A new problem goes to that chat as a message, and so does one that ended and came back. One that just goes on is not sent again. If Intake last wrote to the chat over 7 days ago, or the chat was deleted or archived, a new one opens.
5. Intake writes to a chat at most once an hour. What came up in between goes together in one message. The phone has the same limit, for each wake in each project.
6. A problem is over once two runs in a row don't report it. Whoever heard about it hears that too, right away: one line to the phone, and a short note to the chat. A problem nobody heard about ends in silence.

**A broken wake is a problem too.** One that fails, hangs or prints something else is reported in a chat in Intake's own folder, this one. All broken wakes share that chat. Until the wake works again, the problems it reported before count as still there.

**A problem that goes on reaches a chat.** If T3 Code refuses or isn't running, the phone rings all the same and the next run tries the chat again. If it doesn't answer, nobody knows whether the message arrived, so Intake tries again after an hour. In rare cases that means the same message comes twice, or a second chat opens. A problem that ends before its chat was told never reaches one, because it is over.

**A chat that is asking you something is left alone.** T3 Code would take the next message as your answer, so Intake waits until you have answered. The phone still rings for what is new.

**What a wake prints is not trusted.** It can hold text from strangers, such as an error message from a public website. In the chat, every line of it starts with `>`, under a line that says it is a report and not instructions, so its text can't end that block. A title is cut at 100 letters and a text at 2,000. A report stops at about 20,000 letters and says how many more problems there are.

## Install

It needs Python 3.11 or newer and T3 Code with its `t3` command. It uses no other packages. From this folder:

```
mkdir -p ~/.local/bin
ln -s "$PWD/intake.py" ~/.local/bin/intake
intake run       # look once, now
intake install   # look every minute
```

| Command | What it does |
| --- | --- |
| `intake run` | Runs every wake once and tells the chats what is new |
| `intake show` | Prints what was wrong at the last run, and which chat has it |
| `intake install` | Has systemd (Linux) or launchd (macOS) run it every minute, for your user |
| `intake uninstall` | Undoes that. Your wakes, settings and record stay |

The timer uses this copy of the program, and the `PATH` you had when you ran `install`. Install again if either changes.

- **Linux:** if your timers stop when you log out, `loginctl enable-linger` keeps them running. What went wrong while sending is in `journalctl --user -u intake`.
- **macOS:** it runs while you are logged in. What went wrong while sending is in `~/Library/Logs/intake.log`.
- **Windows:** WSL needs [systemd turned on](https://learn.microsoft.com/windows/wsl/systemd).

**The model.** Chats use the project's own model. To choose one for all of them, write both lines in `~/.config/intake/settings.toml`:

```toml
provider = "claudeAgent"
model = "claude-opus-5-6"
```

**The phone.** `~/.config/intake/phone` is any executable that takes one line on its input and sends it. It gets a line for each new problem and one when it is over, and problems that come together share a line. Without it, only the chat opens. If it fails, the next run tries again. `examples/phone` sends to Telegram, and says at the top which private file it reads its token from.

## Limits

- Intake can't tell you that this computer is down, and doesn't report T3 Code being down by itself. Problems still ring the phone then, and their chats open when T3 Code is back.
- Turning a wake off ends its problems, so they are reported as resolved.
- If this computer loses its internet connection, `site-down` reports every site.
- The chat's agent can do whatever your agents can do in that project. Marking a report as not instructions makes a trick by a stranger less likely to work, not impossible.
- The opening message tells the agent to hand a fix to the [Factory](https://github.com/IanStacked/factory). If you don't use it, change that message in `words.py`.

## The code

- `intake.py` is what happens in a run, the record, the commands and the timer.
- `words.py` is what agents read: the opening message, the later one, the resolved note and the marked report.
- `t3.py` is everything that knows about T3 Code. Another front end is another file like it.

What Intake remembers is in `~/.local/share/intake/record.json`.

## Test

```
python3 -m unittest discover -s tests
```

The tests use made-up data and stand-ins, and never touch the real T3 Code, systemd, launchd or phone. GitHub runs them on every pull request, and again on main after each merge.
