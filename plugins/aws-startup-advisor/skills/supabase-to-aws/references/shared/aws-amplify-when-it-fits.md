# AWS Amplify: when it fits

> Information only. Load this file when the app meets the conditions in "When the pointer applies", or when the user asks about AWS Amplify. It changes no step, gate, validator, or decision of the migration.

## Rules

1. This skill moves the Supabase backend to Aurora PostgreSQL. It does not change where the web app is hosted or how its front end is deployed (Vercel, Netlify, and similar).
2. AWS Amplify is never the default and never the recommendation. The user decides.
3. Never start an Amplify migration, never create Amplify resources, and never edit hosting, build, or deployment settings on any platform. This file has no Amplify commands on purpose.
4. Show the pointer at most once per conversation. It is information, not a recommendation and not the default. An answer to a question the user asks about AWS Amplify is not the pointer. If the conditions hold later in the same conversation, the pointer can still be shown once. Record whether it was shown, and what the user chose, as one plain line in the plan summary ("Record in the plan" below). Do not record it in `preferences.json` or `.phase-status.json`, and do not add a field.
5. State differences as facts that the pages under "Sources" support. Do not rank AWS Amplify against Supabase or Aurora, and do not describe Supabase as lacking anything.
6. No migration rule changes. The Assess intake and plan confirmation still come first, Aurora stays private, no static AWS keys, and the cutover gate stands. Those rules describe Aurora. AWS Amplify has its own access model, described on its own pages.
7. Facts that change. Everything below about AWS Amplify is documented as of the "Pages read" date under "Sources", and plans, limits, versions, Regions, and features can change. Before you answer a question that goes beyond this file, or quote a plan, limit, version, or Region, read the public Amplify user guide (`welcome.html` under "Sources") and the page for that topic, cite it with the date you read it, and tell the user to check their own plan. The "Pages read" date shows how old this file is. If a page cannot be read, say "not confirmed" and point the user to it.

## Names

The AWS pages call the product AWS Amplify (Amplify Gen 3). This skill writes AWS Amplify. The older product is Amplify Hosting, which has its own user guide. The two are different products, and this skill uses those two names.

## What AWS Amplify is

AWS Amplify builds, hosts, and scales a web app. When the app needs a backend, Amplify adds and runs a managed PostgreSQL database (PostgreSQL 17, documented as of 2026-12-11 on the deploy-backend page), user sign-in, and a PostgREST-compatible data API, in the same AWS account. Tables and access rules are SQL migrations in the app repository. Each environment keeps its data in its own backend branches, and each branch has its own database and users. An app has at most one backend, and deleting the app deletes the backend.

Name the engine as PostgreSQL 17, as the Amplify pages do. If the user asks whether it is Aurora: the extensions page links the extension versions to the Aurora PostgreSQL 17 release notes, and the pages say nothing more about the engine. Do not say more than that, and do not confuse it with Amazon Aurora DSQL, which the pages list as a separate integration.

## When the pointer applies

All five conditions must hold. Each one is read from answers and results the skill already has, so no new question is asked.

| # | Condition | Read from |
| - | --------- | --------- |
| 1 | The app is a web app on a framework that Amplify lists: Next.js, Nuxt, Astro, SvelteKit, or a single-page app such as React, Vue, or Angular. For Next.js, Nuxt, Astro, and SvelteKit, the version read from `package.json` and the lockfile is one that the compare page lists under "Framework versions" (snapshot from the page read 2026-12-11: Next.js 15.5.15 and later (16.2 and later is recommended), Nuxt 3 and 4, Astro 5 and later, SvelteKit 2 and 3; read the current page before you rely on a version). The page lists no versions for single-page apps. The frameworks page, https://docs.aws.amazon.com/amplify/latest/userguide/frameworks.html, lists the frameworks Amplify supports | D14, Q15 |
| 2 | The app uses Supabase Auth, or uses the Supabase SDK to read and write tables | D8, D14 |
| 3 | None of these is in use: Realtime subscriptions, SAML sign-in, or an application object that depends on an extension outside the Amplify allowed list. Supabase extensions that no object uses do not count, for example `pg_stat_statements` and `supabase_vault`, and `pg_graphql`, `pg_net`, or `pgsodium` where the project has them installed | D3, D8, and a read-only dependency check of the application schemas |
| 4 | The Q4 drivers do not include `vpc_isolation`, `single_region_ha`, or `operational_control`, and Q7 does not ask for a replica or cross-region DR | Q4, Q7 |
| 5 | The database size is under the per-branch storage limit of the Amplify plan the user would use. Read the limit from the Pricing page when you check this, because limits change. Use the limit of the Basic plan (the smallest) for the check, so no plan question is asked | D2 |

The check runs once, at the Q16 step of Assess A2 (Batch 3), on the Fast Path and the Full Path. It runs also when the app uses only the Supabase SDK for table access and no Q16 is asked. On the Fast Path, Q4 and Q7 take their documented defaults, which satisfy condition 4. If a condition fails or cannot be read, do not show the pointer. If the user asks about AWS Amplify, answer from this file and its sources and skip the conditions.

### Extensions in condition 3

The Amplify allowed list is on the extensions page under "Sources". That page, read 2026-12-11, also names `pg_stat_statements`, `pg_cron`, `dblink`, and `postgres_fdw` as not allowed, and the list can change, so read the current page when you apply condition 3. Apply condition 3 like this:

- No application object may depend on an extension outside the allowed list. D3 lists installed extensions, so it is not enough on its own.
- Supabase extensions that no object uses do not count, for example `pg_stat_statements` and `supabase_vault`, and `pg_graphql`, `pg_net`, or `pgsodium` where the project has them installed.
- An object depends on an extension when a table column default, view, function, trigger, index, or type in the application schemas uses it. Application objects depend on an extension's member functions and types, not on the extension itself, so a `pg_depend` query for `deptype` `n` or `a` rows that point at the extension's own OID returns nothing. Find the member objects first (`pg_depend` rows with `deptype = 'e'` that point at the extension), then find which objects outside the extension depend on them (`deptype` `n` or `a`), and ignore objects owned by an extension schema. Also search column defaults and function bodies for the extension's functions. If the check cannot be read, condition 3 cannot be read and the pointer is not shown.

## What to show

Show this, adapted to the app, and nothing more:

> AWS Amplify is a separate AWS option for web apps that use Supabase Auth or the Supabase SDK. It provides hosting, a managed PostgreSQL database, sign-in, and a PostgREST-compatible data API in one AWS account. It is a different route from the Aurora migration in this plan, so I will continue with the plan unless you want to look at it first: https://docs.aws.amazon.com/amplify/latest/userguide/welcome.html

Then continue the migration as planned. If the user wants to pause and read the guide, wait. The migration state files do not change. The outcome goes into the plan summary as one line ("Record in the plan" below). If the user asks where AWS Amplify is available, point to the Regions in the AWS announcement listed under "Sources" and read the current announcement first, because the Region list can grow or change.

## If the user wants AWS Amplify

If the user says they want AWS Amplify instead of Aurora, after the pointer or at any other time, say this plainly, with only the wording adapted:

> This skill does not support a Supabase-to-Amplify migration yet, so I cannot plan or run one. I can continue with the Aurora plan, or you can stop here and use the Amplify guide on your own. Which do you want?

Continue with the Aurora plan only after the user says so. If the user stops, stop. Do not start an Amplify step, do not create Amplify resources, and do not sketch a partial Amplify migration. A question about AWS Amplify is still answered from this file and its sources (rule 7).

## Record in the plan

The plan carries one plain line that says whether the pointer was shown and what the user chose. Write it when `decision-summary.md` is written (Assess A5), and update it if the answer changes before the user confirms the plan. Put it at the end of the `Justification` cell of the `Migration approach` row. The plan report copies that row word for word, so the line appears in the decision table of `migration-plan.html` and `migration-plan.md`. Use one of these lines, and no `|` character in the cell:

- `Another route offered: AWS Amplify (information only). User chose: Aurora migration.`
- `Another route offered: AWS Amplify (information only). User chose: Amplify.` (the user stopped after the plain statement above)
- `Another route offered: AWS Amplify (information only). User chose: undecided.`
- `Another route offered: none.` (the pointer was not shown)

This adds no JSON field and no gate. The scripts and the report template are unchanged.

## Auth: what differs

- As documented on the pages read 2026-12-10, AWS Amplify sign-in supports email and password, social providers such as Google, Apple, GitHub, and Microsoft, passkeys, emailed links and codes, two-step verification, any OAuth 2.0 or OpenID Connect provider, and an existing Amazon Cognito user pool as a provider. A managed sign-in page can be turned on.
- Users are stored in the backend database. Data API requests run as the signed-in user, so row-level security policies decide what each user can read.
- SAML identity providers are not listed. Auth uses OAuth 2.0 and OpenID Connect providers.
- Passwords do not move into the AWS Amplify backend as hashes. The backend accepts a new password, never a password hash, so each user sets a new password, for example through the password reset that the AWS pages describe. Never pass a bcrypt hash to the backend as the password: it is stored as the literal password, so the hash string signs in and the original password does not. A `passwordHash` field in the create-user call is ignored without an error and leaves the user with no password. Amazon Cognito can import bcrypt password hashes by CSV and also offers a migrate-user Lambda trigger, see `feature-mapping-platform.md`.
- A migration cannot add a trigger on the user table, so the app writes a profile row at the user's first sign-in. `auth.uid()` returns the user id as text.

## PostgREST-style API access: what differs

| Topic | AWS Amplify backend data API | Aurora route in this skill |
| ----- | ---------------------------- | -------------------------- |
| What it serves | Tables and functions in the `public` schema of the backend database that Amplify creates and runs | Your own Aurora cluster. The Aurora Data API takes SQL, not PostgREST queries |
| Query style | PostgREST query syntax at `/rest/<table>`. The path has no version, so the Supabase default `/rest/v1/` path returns 404 | Direct driver, Aurora Data API, API Gateway with Lambda, AppSync, or PostgREST on Fargate (`feature-mapping-platform.md`) |
| Access control | Row-level security on every call. New tables have no grants until a migration adds them. Server code signs requests with AWS credentials for full access, so there is no secret key | The app sets the user id for row-level security (`auth-comparison.md`) |
| Not offered | Realtime subscriptions and GraphQL. One read returns at most 1,000 rows (documented as of 2026-12-11 on the data API page), so large reads are paged. Row counts must be exact: the data API refuses planned and estimated counts | Not applicable |

## Other Supabase features

| Supabase feature | When the AWS Amplify backend does the job, and the limits |
| ---------------- | --------------------------------------------------------- |
| Storage | The AWS pages describe the backend as three parts: database, auth, and data API. They name no storage service. Files go to Amazon S3 through an S3 integration with a bucket in the same AWS account. Row-level security in the backend database can record who owns a file, and the app's server code checks that row before it presigns an S3 request |
| Edge Functions | The backend does not run functions. Run server code inside the app (for example in a Next.js route handler) or as AWS Lambda functions that you deploy with your own tools |
| Realtime | Not offered by the data API. The AWS pages suggest that the app polls the table |
| Scheduled jobs | `pg_cron` is not on the allowed extension list. Run the job outside the backend and have it call the data API, for example as a Lambda function on an Amazon EventBridge Scheduler schedule |
| Extensions | An allowed list that includes pgvector and PostGIS (26 extensions on the page read 2026-12-11). A migration that creates an extension outside the list fails the deployment. Read the current list before you tell the user an extension is or is not allowed |

## How it differs from the Aurora route

- Moving data in. As documented on the pages read 2026-12-11, Amplify tables come from SQL migrations, and data is loaded with `aws amplifygen3 db query` or `psql`. A PostgreSQL connection signs in with a token as the role `amplify_admin` (database logins are not superusers), and a session stays open for up to an hour ([Connect to your database](https://docs.aws.amazon.com/amplify/latest/userguide/backend-database-connect.html), [PostgreSQL differences](https://docs.aws.amazon.com/amplify/latest/userguide/backend-postgres.html)). The pages describe no logical replication, change data capture, or DMS path into the backend database. A large database, or one that needs near-zero downtime, therefore stays on the Aurora route. Read the current pages before you say more.
- Ownership. Amplify creates and runs the backend database for the app. The Aurora cluster in this plan is yours, in your VPC and private.
- Controls. For the Amplify database, the settings documented per environment are maximum capacity and backup retention, and database logins are not superusers. On Aurora you control parameter groups, instances, Multi-AZ, and replicas.
- Network. The Amplify backend has no private VPC endpoint. Requests reach it through its URL, and grants and row-level security policies decide what each role can read and change. The backend URL and the publishable key are public by design. Server code can reach private resources in a VPC through a network connector. The plans page lists VPC connectivity on the Pro and Pro Plus plans, not on Basic (documented as of 2026-12-11; check the current plans page and the user's own plan).
- Billing. Amplify is billed by plan, with allowances and a free Basic plan (plans page read 2026-12-11; check the current page for prices and allowances). Aurora is billed by usage, as in the Assess cost analysis.

## Sources

Pages read 2026-12-10. The compare, frameworks, backend, extensions, connect, and PostgreSQL differences pages were read again 2026-12-11. Check them again, and update this date, whenever this file changes. A page can change after this date, so for a question about a plan, limit, version, or Region, read the current page first.

| Topic | Page |
| ----- | ---- |
| What AWS Amplify is, user guide start | https://docs.aws.amazon.com/amplify/latest/userguide/welcome.html |
| Product names, Amplify Hosting compared, framework versions | https://docs.aws.amazon.com/amplify/latest/userguide/amplify-gen3-vs-amplify-hosting.html |
| Backend parts, PostgreSQL 17, branches, settings | https://docs.aws.amazon.com/amplify/latest/userguide/deploy-backend.html and https://docs.aws.amazon.com/amplify/latest/userguide/backend-how-it-works.html |
| Auth methods, Cognito user pool as provider | https://docs.aws.amazon.com/amplify/latest/userguide/backend-auth.html |
| OAuth 2.0 and OpenID Connect, SAML | https://docs.aws.amazon.com/amplify/latest/userguide/backend-auth-social.html |
| Users, passwords, profile rows | https://docs.aws.amazon.com/amplify/latest/userguide/backend-users.html |
| Data API, keys and roles | https://docs.aws.amazon.com/amplify/latest/userguide/backend-data-api.html and https://docs.aws.amazon.com/amplify/latest/userguide/backend-keys.html |
| Extensions | https://docs.aws.amazon.com/amplify/latest/userguide/backend-extensions.html |
| PostgreSQL differences, scheduled jobs | https://docs.aws.amazon.com/amplify/latest/userguide/backend-postgres.html |
| Connecting to the database (token sign-in, `amplify_admin`, session length) | https://docs.aws.amazon.com/amplify/latest/userguide/backend-database-connect.html |
| Storage with S3 | https://docs.aws.amazon.com/amplify/latest/userguide/integrations-amazon-s3.html |
| Server code and Lambda | https://docs.aws.amazon.com/amplify/latest/userguide/backend-server-logic.html |
| Frameworks | https://docs.aws.amazon.com/amplify/latest/userguide/frameworks.html |
| Plans and limits | https://docs.aws.amazon.com/amplify/latest/userguide/pricing.html |
| Network connector, no private VPC endpoint for the backend | https://docs.aws.amazon.com/amplify/latest/userguide/customize-your-app-vpc.html |
| Available Regions, free plan | https://aws.amazon.com/about-aws/whats-new/2026/11/reintroducing-aws-amplify-for-web-apps/ |
