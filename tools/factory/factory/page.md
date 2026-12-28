The Factory takes an approved change to a pull request ready to merge, while this chat stays in charge of the bigger picture: what the person is trying to get, and whether they have it yet.

A big goal can go to the Factory as several builds at once, while this chat keeps track of the whole and whether it holds together when someone uses it. Builds that touch the same files can still run together, because sorting out a merge conflict is usually much cheaper than waiting. A build only needs to wait for something it can't start without, and a first version of that is often enough.

`factory start "<brief>"` sends the brief and everything the person wrote in this chat to a builder in its own copy of the project, runs the project's tests, and runs a fresh reviewer. Because the builder gets the person's own words and can look up the rest of the chat, the brief only needs to name what was agreed; loose absolutes like "never" or "nothing" in a brief tend to get built literally.

When the review finishes, the Factory sends this chat the diff size, test result, and the reviewer's findings: **Breaks** (failures in normal use) and **Can go** (code that could be cut or simplified). The reviewer advises; this chat decides what happens next:
- `factory fix <task> "<words>"` sends your words to the builder (not the reviewer's list). After a fix, the same reviewer checks the fix diff.
- `factory ship <task> "<notes>"` pushes and opens (or updates) the pull request. The pull request shows every finding the reviewer raised, fixed or not, beside your notes. If this chat merges it, the person only knows what was left alone if this chat says so.

After the pull request opens, the Factory watches for comments, failed checks and conflicts, and sends news to this chat. After the merge this chat hears if other open chats have built in the project too. The Factory keeps watching the checks that run after it, and messages this chat about those only if something went wrong, so the chat can be settled once it's merged. The Factory doesn't merge.
