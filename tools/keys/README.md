# Keys

Lets agents use a secret without handling it. A secret stays in [Bitwarden Secrets Manager](https://bitwarden.com/products/secrets-manager/), and one command gets it for as long as it runs:

```
keys run cloudflare-workers -- npx wrangler deploy
```

If the command prints the key, `[cloudflare-workers, blanked out]` shows in its place, so it doesn't end up in a saved chat. Everything else, and the exit code, comes through as it is.

If there is no Cloudflare key for the job yet, an agent makes one that can do only what it names:

```
keys make cloudflare-workers "Workers Scripts Write" "Workers Routes Write" --zone ID
```

| Command | What it does |
| --- | --- |
| `keys` | Lists the keys and what the ones made here can do, never the keys themselves |
| `keys run NAME -- COMMAND...` | Runs a command with that one key |
| `keys make NAME PERMISSION... [--zone ID]...` | Makes a Cloudflare key and saves it in Bitwarden |
| `keys drop NAME` | Cancels a key made here, at Cloudflare and in Bitwarden |
| `keys setup [FILE]` | Saves the access token to Bitwarden |

A key made here reaches the command as `CLOUDFLARE_API_TOKEN`, with `CLOUDFLARE_ACCOUNT_ID` beside it. Any other secret you put in the Bitwarden project reaches it under its own name, so call it what the program expects, such as `OPENAI_API_KEY`.

## What it protects against

**It stops accidents, and not an agent that goes looking.** The access token is a file that any program under your account can read, and a command can do what it likes with the key it gets: save it, send it, or print it in another form, such as base64, that isn't blanked out. A real wall needs a separate user account on the computer, and this has none.

What limits the damage is what the keys can do:

- **The access token opens one Bitwarden project,** made for this. `keys setup` refuses one that opens more. Keep out of it what no agent should use.
- **A key made here does only what it was asked for,** and `keys drop` cancels it. It doesn't expire by itself.
- **It never gets a permission over keys themselves,** and no command gets the key that makes keys.

It doesn't decide whether something may be published. That is still yours to say.

## Set it up

Only you can do this, once:

1. **At Cloudflare,** under My Profile → API Tokens, create a token from the template **Create additional tokens**. This is the key that makes keys. It has to be a token of your user, not of the account.
2. **In Bitwarden Secrets Manager,** make a project for this and nothing else. Put two secrets in it: `CLOUDFLARE_TOKEN_MAKER`, the token from step 1, and `CLOUDFLARE_ACCOUNT_ID`, which is on your account's page at Cloudflare. Without these two everything works except `keys make`.
3. **There too,** make a machine account that can read and write that project and no other, and an access token for it.
4. **On this computer,** install Bitwarden's command [`bws`](https://bitwarden.com/help/secrets-manager-cli/), turn on the add-on `keys`, and run `keys setup`. It asks for the access token. An agent can do this step if it has the token in a file: `keys setup FILE`. It is saved in `~/.config/keys/access-token`, which only your account can read.

## Publishing a Worker on its own domain

It needs the two permissions above: Workers Scripts Write on the account and Workers Routes Write on the domain, as [Cloudflare says](https://developers.cloudflare.com/workers/authorization/workers/). The id of the zone, which is what Cloudflare calls a domain, is on its overview page there. `keys` shows it for each key that has one, so an agent can look it up from an earlier key.

- **One key serves every Worker on the domain,** so one called `cloudflare-workers` is enough. Cloudflare can't limit custom domains to one Worker yet, and the key can change any Worker in the account.
- **A Worker that uses more may need more.** Creating a D1 database takes `D1 Write`, for example. If a permission is missing, `keys drop` the key and make it again with that one added. A name that Cloudflare doesn't have gets you the closest ones.
- **Wrangler asks nothing,** because it writes to `keys` and not to a terminal. If the domain already belongs to another Worker or has a DNS record, it takes it over without asking.

## What to know

- `bws` takes a new secret only as an argument, so for a moment `keys make` shows it in this computer's list of running programs.
- `bws` can't look a secret up by name. So `keys` itself reads the whole project each time, and passes on the one.

## Test

```
uv run --no-project --with pytest python -m pytest -q tests
```

The tests run the real command. Bitwarden's `bws` and Cloudflare are made up.
