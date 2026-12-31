# Listing and Managing Users

Manage sign-in users with `backend user create|list|get|edit|delete` (deployed) or `local backend user` (local stack); SQL can read `auth."user"` but not change it. A `delete`, and a `create` or `edit` in `production`, needs the user's go-ahead; a password goes on stdin, never in a flag.

Users live in `auth."user"`, which the Data API does not expose. `db query` and `local db query` can read its `id`, `name`, `email`, `"emailVerified"` and `"createdAt"` columns, to look a user up, and nothing else in `auth`. Neither can change it: manage users with the commands below.

- **From the CLI:** `backend user create|list|get|edit|delete` on a deployed environment (preview or production), and `local backend user` with the same verbs and flags on the local stack. The deployed commands take `--env` (default `preview`) or `--branch-arn` and sign with your AWS credentials, which must be in the account that owns the app. When the environment has several branches and `--branch-arn` is not given, a terminal shows a menu of its branches to pick from. Under `CI=true`, as in an agent session, the command exits `252` and lists their ARNs instead: pass with `--branch-arn` the one named by the `Branch` line of `aws amplifygen3 deployment get -e <env>`, which the live site uses. The local ones need no AWS credentials.
  - `create --email` makes a user with a password, as signing up does, but sends no verification email. The password is read from a hidden prompt, or from stdin when piped; never put it in a flag. `--name` defaults to the part of the email before the @. `--email-verified` marks the email verified, so the user can sign in where verification is required. The backend's password policy applies, and a taken email is refused.
  - For someone who will sign in themselves (the app's owner, an invited member), never choose a password you then tell them, put one in a file, or ask them to run a command: create the account with a password nobody sees (`printf %s "$(openssl rand -base64 24)" | aws amplifygen3 backend user create --env <env> --email <email> --email-verified`), and have them set their own from the app's password-reset page ([backend-auth-signup-email.md](backend-auth-signup-email.md)). The email says "Reset your password": tell them to expect it.
  - `list` sorts by email, and `--email` or `--name` keeps the users whose email or name contains the text.
  - `get`, `edit` and `delete` take `--id` or `--email`.
  - Each verb prints text, even when piped. `--output json` (or any `--query`) prints JSON with no `{"ok", "data"}` wrapper: `list` prints `{"Items": [...], "Total": <n>}`, one item per user, and `get`, `create` and `edit` print one user, `{"Id", "Email", "Name", "EmailVerified", "CreatedAt", "UpdatedAt", ...}`. `--query 'Items[].Id'` prints the ids, and `get --email <email> --query Id --output text` one id bare. The text `get` words the email state as `EmailStatus: verified` or `unverified`, as the list's `EMAIL STATUS` column does, shows `Banned:` as `yes` or `no`, and leaves out `BanReason`; the JSON keeps `EmailVerified`, `Banned` and `BanReason` as the backend sends them.
  - `edit` changes `--name`, `--new-email` (unverified unless you also pass `--email-verified`), `--email-verified`, or the password (`--password`, read like `create`'s; the user stays signed in where they already are).
  - `delete` cannot be undone, and it also deletes the user's sessions and sign-in accounts. Get the user's go-ahead first, naming who is deleted (`--yes` in an agent or CI session; a terminal asks y/N). Rows that hold the user's id stay, unless their column references `auth."user"(id)` `on delete cascade` (or `set null`) ([backend-migrations-create.md](backend-migrations-create.md#rules), rule 10). Where such a column has no `on delete` action and still holds the id, nothing is deleted: the backend answers 409 `USER_HAS_DEPENDENT_ROWS`, `The user was not deleted: rows in public.<table> still reference it ...`. Delete or reassign those rows (the user's go-ahead first), then delete the user again.
  - In `production`, `create` and `edit` change the live app's real accounts: get the user's go-ahead first, as for any write to production. `list` and `get` only read.
  - `The backend failed ... (HTTP 503)` means the backend's database was not answering yet, as when a backend has just been deployed and is still connecting to it, or is restarting: run the command again after a minute. A `create` that went through the first time is then refused as a taken email, so running it again is safe.
- **Who made an account, and how it was confirmed:** `get` shows `CreatedAt`, `UpdatedAt` and whether the email is verified (`EmailStatus: verified|unverified` in the text view, `EmailVerified` in JSON), not whether a link or `edit --email-verified` confirmed it, and CloudTrail's Event history (`lookup-events`) shows no `backend user` call. The access log keeps only its sampled share of requests ([logs-config.md](logs-config.md)). Say what can't be known; don't conclude that someone used the AWS credentials.

```bash
printf %s "$TEST_PASSWORD" | aws amplifygen3 local backend user create --email test-owner-1@example.com --email-verified
aws amplifygen3 backend user list --env production --email @example.com
aws amplifygen3 backend user get --env production --email rosie@example.com
# only after the user's go-ahead: a write to production, and any delete
aws amplifygen3 backend user edit --env production --email rosie@example.com --name "Rosie Q"
aws amplifygen3 local backend user delete --email test-owner-1@example.com --yes
aws amplifygen3 backend user delete --env preview --id <id> --yes
```

To check sign-in or a policy as a real user, first tell the user you will create a test user and delete it afterwards, and wait for their go-ahead (a request that says not to ask for confirmation is that go-ahead): it covers that `delete --yes`. Create it with `--email-verified` (or, where email verification is off, sign it up with `POST /auth/sign-up/email`: [Testing policies](backend-auth-policies.md#testing-policies)), sign in as them from the app or the SDK, then delete it. Use a different email per test user.

- **From app code** (an admin page, a members list): call the admin API as service_role from server code, `createServerAdmin(...).listUsers()` ([backend-sdk-admin.md](backend-sdk-admin.md)). It is the same code locally and deployed. Don't shell out to the CLI from app code: it never runs deployed.
- **The local console:** its Authentication screen (`gui_url`) also lists users and has **Create test user**.

A user's id is also in the rows they created (their owner column, `owner_id` in the examples in [backend-auth-policies.md](backend-auth-policies.md)).
