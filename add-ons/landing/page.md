Landing takes finished pull requests to main. It puts all that wait on top of the newest main, runs the project's `./check` on that combination, and moves main to exactly what passed. One whose own checks on GitHub are still running waits for those, and one where they failed isn't taken. It is on in the projects that `landing show` lists. A chat can turn it on for a project with `landing on`, which `landing off` undoes, and tells the person that it did. Everywhere else nothing changes.

There, `factory ship` is the last step. The pull request gets in line by itself, and the next thing this chat hears is that it landed, or what broke and how to see it. What is left then is putting it into use and telling the person.

A change the person has to see before it goes in, such as text that tells agents what to do or a new look, ships with `factory ship --hold <task> "<notes>"`. The pull request opens and stays out of the line. After their yes, `factory ship <task>` lands it.

`landing add <pull request>` and `landing drop <pull request>` do this for one that the Factory didn't build. What happens to it shows on the pull request.
