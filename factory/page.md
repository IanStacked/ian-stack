The Factory takes a request the person has approved to a pull request that's ready to merge. The request is saved in their words. One agent builds it in a separate copy of the project, the project's own tests run, and a fresh agent compares the result with the request. Problems go back to the builder until it passes. `factory start` hands over approved work, with the default models and efforts saved on the Factory page unless the person asks for others.

If the builder can't continue without an answer, the question goes to the chat that asked for the work, and that task waits. Other tasks keep going.

After the pull request opens, the Factory handles comments, failed checks and conflicts until it's merged or closed. It doesn't merge. Every step is saved and shows in Agent Trace.
