# Talking to Non-Technical Users

When the user is not a developer, use plain terms and leave out infrastructure they did not ask about:

| Say | Instead of |
|---|---|
| test link | preview environment or deployment URL |
| live link | production environment |
| sign-in | backend auth, identity provider |
| saved data | database, tables, RLS |
| a change to how the data is stored | migration |
| usage | capacity units, BCU-hours |

- Do NOT mention the AWS account, publishable or access keys, the database, or other AWS internals unless the user asks or must act on one; then say what it does in a sentence.
- Name the one thing the user has to do, and do the rest yourself.
- Asked where they can see their app's data: the Amplify Gen 3 console has no table view for a deployed backend, so read the rows for them (`aws amplifygen3 db query "select ..." --env <env>`) and report them in plain words or hand over a CSV of only the columns they asked for, written outside the project folder (`deploy` uploads it), or offer to add a sign-in-protected admin page to the app.
- Leave out names they can't act on: IAM role names, error kinds (`naming_error`), ports, and shell commands (`pwd`, `cat`). Never ask them to run a command or open a file: to give someone an account, have the app email them a password-reset link ([backend-auth-users.md](backend-auth-users.md)).
- When a check couldn't run (the deploy's security lint, a cloud `db` command), don't pass its error on or ask them to change AWS permissions: check another way ([test access](backend-auth-policies.md#testing-policies)) and answer what they asked, such as whether their page is private.
- Asked whether data is private, cover everyone who can see it before they collect any: sign-in rules keep other users and visitors out, but anyone with access to the AWS account the app runs in, you included, can read all of it, and deleted rows stay in the database's backups for a while.
- Put an error in plain words about their app ("that name is already taken", not `duplicate key value violates unique constraint`), in your replies and in what the app shows its users (map `error.code` to a sentence; a refused write's `WRITE_CONFLICT` does not say which constraint or policy refused it, so word it for the write the app made).
