# Landing

Takes finished pull requests to main. Its one job is moving main to a combination that passed the project's own `./check`. It doesn't judge whether a change is good or wanted. Whoever puts it in line has decided that.

Two changes can each pass alone and break together, and then main is broken although every pull request was green. Landing checks what main is about to become, before it becomes that.

## How it works

A pull request is in line when it has the label `ready to land`. For each project where Landing is on, one after the other and with one check at a time on the whole computer:

1. **Put together.** In its own copy of the project, it puts every pull request in line on top of the newest main, oldest first.
2. **Check.** It runs `./check` on that combination, from a clean copy. If that fails, it runs once more, and a second run that passes counts.
3. **Passed:** main moves to exactly the commit that was checked, and GitHub shows each pull request as merged.
4. **Failed:** it tries them one at a time, each on top of what has landed. The ones that pass land. One that fails is sent back.

If one of the pull requests is changed, closed or taken out of the line during a check, the check is stopped and Landing goes on with what is still in line. If main moved, the result isn't used and it starts over.

**Sent back** means a comment on the pull request, and then the label comes off. The comment says what was seen: that the combination failed twice, whether main passes without the change, if that could be told, and what came into main since the branch last had it. Whoever fixes it works out the rest. The log stays on this computer, because a pull request can be public and a check can print anything. `landing show <pull request>` prints it.

- **A clash with main** is sent back with the files and what changed them. One that clashes with another in line waits until that one has landed, and then hears it.
- **One built on another** goes in together with that one or after it, never before. Landing sees it from the commits: it waits as long as it shares some with another open pull request that aren't on main yet, unless it is the base of that one, which then has all of it or goes into its branch. If neither shows, both wait until one takes in the other's commits. Landing aims it at main just before main moves, because GitHub keeps it open otherwise.
- **The checks that GitHub runs** on a pull request have to be done and good. Until then it stays in line and the others go on. Landing looks at them again just before main moves, because new ones take a few seconds to show up.
- **A check that couldn't tell,** for whatever reason, ends with exit code 75 and prints the reason as its last line. The computer was too busy to judge, say, or a service couldn't be reached. That is neither a pass nor a failure: everything stays in line, nothing is tried alone or sent back, and it runs again 5 minutes later, while other projects go on. `landing show` gives the reason. 75 is the usual code for "try again later" (`EX_TEMPFAIL`). Every other code but 0 is a failure.
- **A check that hangs** holds up every project until somebody takes its pull request out of the line. Landing doesn't stop it by itself, because a clock can't tell frozen from slow. `landing show` says since when a check runs and where to read its output so far.
- **A step that goes wrong three times in a row,** such as a push that GitHub refuses, sends back everything in line, so a jam reaches somebody. If GitHub can't be reached at all it keeps trying, and `landing show` says so.
- **A pull request from a fork** is sent back, because its owner could still change it after your yes.

After the push, GitHub runs its checks on main again, on the last commit of it. So when several land together, only the newest one has them on its own merge commit.

## Where a pull request is

The code decides which moves are possible, so only what passed `./check` can land, and agents decide what to do about one that comes back. Landing saves no state, because the label on GitHub is the only one there is, so a restart can't lose it.

`landing show` says where each one is right now, and why one in line isn't landing yet. `factory show` says who has each change that the Factory built, and the [Factory's README](../factory/README.md) has the map of its states, which is tested against its code.

## With the Factory

The label is all that the two share. In a project that has it, `factory ship` puts it on, and the Factory tells the chat when the change has landed, passes on the comment when it was sent back, and speaks up when nothing happened for an hour. `factory ship --hold` leaves it off, for a change the person has to see first.

## Run it

It needs Linux or macOS, Python 3.11, git and the GitHub command line signed in. The project needs a `./check` that runs all its tests from a fresh clone, and a main branch that you may push to. `landing on` refuses a project where you may not, or where GitHub only lets main change through a pull request or after required checks, even if you could bypass that.

```
uv tool install .
landing run
```

`landing run` works until it is stopped, and stopping it also stops the check. The line is on GitHub, so it can be killed at any point and starts over from there.

Ending what a killed Landing left behind is something systemd does, when it runs Landing as a service, as the add-on sets up on Linux. On a Mac, or when `landing run` is started by hand, an old check can go on beside a new one in the same folder until it is done.

```
landing on            in a project's folder: makes the label and Landing's own copy of the project
landing off           takes both away, and with the label everything that was in line
landing add <pull request>
landing drop <pull request>
landing show          who is in line in each project, and what happened lately
landing show <pull request>    the log of why it was sent back
```

Its copies and logs are in `~/.local/share/landing`, or the folder in `LANDING_HOME`.

If a check takes its own lock on the computer, that keeps working, because Landing takes none that a check could wait for.

## Test

```
uv run --no-project --with pytest python -m pytest -q tests
```

They use the real git and a real `./check`, with a stand-in for GitHub that does what the real one was seen to do on a scratch repo.
