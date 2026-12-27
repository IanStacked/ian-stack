# Backups

Saves a list of folders every night to two drives, sends each night to another computer, and restores them.

## How it works

**The list** is one text file, `~/.config/backups/list.toml`. It says what to save, where to save it, and how many nights to keep. Each thing to save has a name and a path. It can also say what to leave out, or name the only parts to take. [list.example.toml](list.example.toml) shows every setting there is.

**Each night** becomes a folder named by its date and time, with one folder inside for each name on the list:

```
~/backups/
  .made-by-backups
  2026-01-30_030000/
  2026-01-31_030000/
    notes/
    recipes/recipes.sqlite
    music-app/library.sqlite
    music-app/playlists/
```

Every night is a full copy you can open and read without this program. The copying is done by `rsync`. A file with the same size, date and permissions as in the last good night isn't copied again. It becomes a hard link (`--link-dest`): a second name for the file already saved, so it takes no more space. Only saved nights share files with each other, never with your originals. A drive that can't hold hard links gets a full copy every night. Because the nights share files, editing a file inside one night changes it in the others too. Restore it first, then edit.

Unchanged files are not read again, so a saved file that goes bad on the drive isn't noticed, and a file changed without its size or date changing isn't either. Databases are always copied again.

**Databases** can change while they are being copied, which would leave a broken copy. So each copied file that turns out to be a SQLite database is replaced by one made with SQLite's own backup, which gives the database as it was at one moment. SQLite then checks the copy, and a damaged one fails the night. If the copy is the same as the one in the last good night, that one is shared. SQLite may leave two small working files, ending in `-wal` and `-shm`, beside the original. If something holds a database locked for 30 seconds, that database is reported as failed and the rest carries on.

**A night is good only if everything on the list was saved,** except what is marked optional. Files inside a saved folder may come and go during the copy, but whatever the list names must be there from start to end. Until then its folder is called `unfinished`. It gets its date at the very end. If anything fails, it stays `unfinished`, the good nights stay as they are, and the next run starts it again. A folder with no files to save also fails the night if it had files in its last good night, because that usually means a drive isn't mounted or something was deleted by mistake. If you emptied it on purpose, put any file in it.

**Something that may not be there** can have `optional = true`. While its path doesn't exist, it is skipped, the night is still good, and `run` and `status` say so. Once a kept night has it, it is no longer skipped: if it then disappears, the night fails.

**Old nights** are deleted only after a new good one is in place. The last 14 dates are kept. If you save twice on one date, the newer one is kept.

**The folder saved to belongs to this program.** It must be new or empty the first time. The program puts a file called `.made-by-backups` in it, and refuses any other folder that already holds something, so it never deletes files it didn't make.

**Each place is separate.** Each drive is copied to straight from your folders and has its own full set of nights, so one failing doesn't stop the other. If the second drive isn't mounted, nothing is written at its path and the run says it failed.

**Another computer** can get the nights too, so losing this one doesn't lose them. Every hour, at 20 past, the program asks over SSH which nights are there. If the last good one is missing, it is packed into one file, such as `2026-01-31_030000.tar.gz`, and sent. It is called `sending.tar.gz` until all of it has arrived, so a night cut off on the way never looks whole. After that, dates past the last `keep` are deleted there. Nothing else in that folder is touched.

That computer may be off. The next hour tries again, and `status` says when the last try didn't work, but it is only a problem once the newest night there is more than 3 days old. `status` doesn't connect: it tells you what was there the last time the computer was reached.

**The copies are private.** The folder saved to, and each night in it, can be opened only by you, even if the folder was open to others before. Files inside keep their own permissions, so they come back as they were.

**Leaving things out.** A pattern in `leave_out` matches a file or folder by its name, or by its path inside the saved folder. `*` stands for anything. Leaving out a folder leaves out everything in it, except a part inside it that `only` names. For a folder that also holds secrets, `only` is safer: anything new that appears there is not copied. Links inside a saved folder are saved as links, not as what they point to. A path written in the list must be a real one: if it is a link or goes through one, that entry fails, so a link can't bring in something you didn't list.

## Commands

| Command | What it does |
| --- | --- |
| `./backups.py run` | Saves everything now |
| `./backups.py send` | Sends the last good night to each other computer now |
| `./backups.py status` | Shows the last good night in each place and on each other computer, the space used, and anything failed or late |
| `./backups.py restore ~/restored` | Copies the latest good night into a new folder |
| `./backups.py restore ~/restored --night 2026-01-31 --name notes` | Copies one name from one night |

Restore uses whichever place has the newest good night, and stops if the folder you name already exists. The copy is made in `~/restored.partial` and gets its real name only once it is complete. If a restore stops halfway, move or delete that folder before trying again. Nothing is ever put back over the originals; you move it yourself. `run`, `send` and `status` exit with an error when something is wrong. What went wrong in the last run is kept beside the list, in `list.last-run.json`. A place is late when its last good night is more than 26 hours old.

After `install`, a place with nothing saved yet is not a problem: `status` says that its first backup runs at 03:00. It becomes one if no run has reached it after 26 hours. Installing again doesn't restart that count. A place you add to the list later gets 26 hours from the last run.

**Putting a SQLite database back:** before copying it over the live one, stop the program that uses it and move aside any `-wal`, `-shm` and `-journal` files beside the live one.

If this computer is lost, the second drive is enough: open the newest dated folder and copy out what you need.

### Getting it back from the other computer

That computer alone is enough too, without this program. Copy the newest dated file from it to the new computer, with a USB stick or like this, and unpack it there:

```
sftp me@my-pc:/D:/Backups/2026-01-31_030000.tar.gz .
tar -xpzf 2026-01-31_030000.tar.gz
```

That gives the folder `2026-01-31_030000`, the same as on the drives. Copy out what you need. On Windows, unpack it inside WSL, because Windows doesn't allow some file names that Linux does.

## Install

It needs Python 3.12 or newer and rsync, on Linux or macOS. On Windows, use it inside [WSL](https://learn.microsoft.com/windows/wsl/), where it runs as on Linux.

```
mkdir -p ~/.config/backups
cp list.example.toml ~/.config/backups/list.toml   # then edit it
./backups.py run                                   # save once and see that it works
./backups.py install                               # save every night at 03:00
```

**To send to another computer,** turn on its SSH server (on Windows it is an optional feature called OpenSSH Server, on a Mac it is Remote Login) and let this computer in with a key that has no passphrase. Make a folder there for the nights of this computer only. Then add this to the list and try it while that computer is on:

```
[[send]]
to = "me@my-pc"          # as you would write it after ssh
folder = "/D:/Backups"   # on Windows, D:\Backups is written like this
```

```
ssh me@my-pc             # once, to accept its key
./backups.py send
```

Packing needs free space for one compressed night on the drive that holds it.

**On Linux,** `install` writes a systemd timer for your user. A night missed because the computer was off is made up when it starts. A failed run is tried again after 10 minutes, up to three tries in all, because the second drive can mount a little after the computer starts. If your user's timers stop when you log out, `loginctl enable-linger` keeps them running.

The timer files are `backups` and `backups-send`, each with a `.timer` and a `.service`, in `~/.config/systemd/user`.

**On macOS,** `install` writes two launchd jobs for your user, `com.ianstacked.backups.plist` and `com.ianstacked.backups-send.plist` in `~/Library/LaunchAgents`. If the Mac was asleep at 03:00, the night is saved on waking. If it was off, that night is missed, and a failed run isn't tried again until the next night. `./backups.py status` shows both. To save folders macOS protects, such as Documents, allow Python under Full Disk Access in System Settings.

The rsync that comes with macOS works, but `brew install rsync` before `install` is better. The built-in one fails the night if a file, such as a busy database, keeps changing while it is copied, or sometimes if one is deleted. It also doesn't notice a file whose permissions changed and nothing else.

**On both,** the timers run this copy of the program, so install again if you move the folder. `./backups.py uninstall` removes the timers and leaves the list and the saved copies alone. If files with the timer's names are there but this program didn't make them, both commands stop and change nothing.

## Tests

```
python3 -m unittest discover -s tests
```

They use made-up files in temporary folders. Sending uses the real `sftp` and its server on this computer, without a network.
