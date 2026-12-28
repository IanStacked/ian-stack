# The repo layer

Agents do better work in a project that can answer three questions. The questions fit any project, and the answers differ in each.

1. **Is it healthy?** One command that checks the project, runs the same here and on GitHub, and names what broke. It also runs in parts, such as `./check fast` or `./check bodies`, so an agent can check one thing in seconds.
2. **Does it really work?** A real test runs the actual product the way a person uses it, like a game where bots play a full match through the normal controls. What most needs to work is the person's call, so a real test starts as a conversation with them. It keeps its worth by being part of the check command, so it runs on every change, and by growing with the product: when people can do something new, the test does it too. A part that no longer helps catch real problems can go.

   Running the real product can also show what a change did, beyond pass or fail. In a game, a few hundred bot matches on the old and new versions can compare round length, hit rate and the biggest sudden jump in speed. That can bring up problems nobody wrote a test for. These measurements sit alongside the real test. One is worth keeping while it helps make the product better, and can go when it doesn't.
3. **What makes this mistake harder to repeat?** A simpler design can remove it, a check can catch it, and a written instruction can only ask. Every check also has to be maintained.

A small or throwaway project may need none of this. When a break would really hurt and an answer is missing, that is worth bringing to the person.
