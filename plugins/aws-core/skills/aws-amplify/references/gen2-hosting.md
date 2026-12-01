# Gen 2: Amplify Hosting, Environments, Custom Domains, Rollback

`aws amplify create-app`, an IAM service role, `create-branch` and `start-job`, with an `amplify.yml` whose backend phase runs `npx ampx pipeline-deploy`; each Git branch deploys its own backend. Common mistakes: no IAM service role; wrong `baseDirectory` (blank page); `appRoot` with a leading slash; committed `amplify_outputs.json`; reused `package.json` name; hardcoded or echoed secrets; sandbox secrets expected in hosted branches.

## Amplify Hosting

Check `npx ampx --version`, `aws sts get-caller-identity`, Node.js `^18.19.0 || ^20.6.0 || >=22` and `.gitignore` first. Builds are framework-aware (from `package.json`) and serve Next.js SSR with no manual CloudFront. URL: `https://<branch>.<app-id>.amplifyapp.com`.

```bash
  # 1. App. --repository takes the repository's URL, https://github.com/<user>/<repo>
APP_ID=$(aws amplify create-app --name my-app --repository "https://github.com/<user>/<repo>" \
  --access-token "$(gh auth token)" --query 'app.appId' --output text)

  # 2. IAM service role: all three steps required, else deploys fail with AccessDeniedException
ROLE_NAME="AmplifyBackendRole-${APP_ID}"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
APP_ARN=$(aws amplify get-app --app-id "$APP_ID" --query 'app.appArn' --output text)
  # Only Amplify, for this app's branches in this account, may assume the role (confused-deputy protection;
  # the Amplify user guide's aws:SourceArn is the branch ARN)
aws iam create-role --role-name "$ROLE_NAME" --assume-role-policy-document "$(jq -n \
  --arg acct "$ACCOUNT" --arg arn "${APP_ARN}/branches/*" \
  '{Version: "2012-10-17", Statement: [{Effect: "Allow", Principal: {Service: "amplify.amazonaws.com"},
    Action: "sts:AssumeRole", Condition: {StringEquals: {"aws:SourceAccount": $acct}, ArnLike: {"aws:SourceArn": $arn}}}]}')"
  # AmplifyBackendDeployFullAccess is the AWS managed policy for Gen 2 backend deploys. It manages the account's
  # amplify-* stacks and /amplify/* parameters, updates AppSync APIs and amplify-* Lambda functions itself, and
  # lets the CDK assume its deploy role. The CDK execution role creates the backend's resources, and it has
  # AdministratorAccess by default. To narrow that, bootstrap with a narrower policy and a permissions boundary
  # (cdk bootstrap --cloudformation-execution-policies <arn> --custom-permissions-boundary <name>): it applies
  # to every CDK app in the account and Region, so check their deploys. Attach this policy to this role only.
aws iam attach-role-policy --role-name "$ROLE_NAME" \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmplifyBackendDeployFullAccess
ROLE_ARN=$(aws iam get-role --role-name "$ROLE_NAME" --query 'Role.Arn' --output text)
aws amplify update-app --app-id "$APP_ID" --iam-service-role-arn "$ROLE_ARN"

  # 3. Branch; 4. build (after amplify.yml is pushed); 5. check
aws amplify create-branch --app-id "$APP_ID" --branch-name main
aws amplify start-job --app-id "$APP_ID" --branch-name main --job-type RELEASE
aws amplify list-jobs --app-id "$APP_ID" --branch-name main --query 'jobSummaries[0].status'
```

`amplify.yml` at the project root; `npx ampx pipeline-deploy` deploys the backend and generates `amplify_outputs.json` in the build:

```yaml
version: 1
backend:
  phases:
    build:
      commands:
        - npm ci --cache .npm --prefer-offline
        - npx ampx pipeline-deploy --branch $AWS_BRANCH --app-id $AWS_APP_ID
frontend:
  phases:
    build:
      commands:
        - npm ci
        - npm run build
  artifacts:
    baseDirectory: dist   # per framework
    files:
      - '**/*'
  cache:
    paths:
      - .npm/**/*
      - node_modules/**/*
```

- `baseDirectory` MUST match the framework: Vite (React/Vue) `dist`, CRA `build`, Next.js static export `out`, Next.js SSR `.next`, Angular `dist/<project-name>/browser`. A wrong value silently deploys a blank page.
- Amplify Hosting sets `$AWS_BRANCH` and `$AWS_APP_ID`; other CI (GitHub Actions, CodePipeline) MUST set them or equivalents.
- Monorepo: `appRoot: packages/web` in `amplify.yml`, with NO leading slash. Only ONE app runs `pipeline-deploy`; the others run `npx ampx generate outputs --app-id <backend-app-id> --branch <branch>`. Run `npm ci` at the repo root, not inside `appRoot`.

## Environments, custom domains, rollback

Each Git branch deploys independently with its own backend (Cognito pool, AppSync API, DynamoDB tables); set each branch's secrets separately.

```bash
git checkout -b staging && git push origin staging
aws amplify create-branch --app-id "$APP_ID" --branch-name staging
aws amplify start-job --app-id "$APP_ID" --branch-name staging --job-type RELEASE

aws amplify create-domain-association --app-id "$APP_ID" --domain-name example.com \
  --sub-domain-settings '[{"prefix": "", "branchName": "main"}, {"prefix": "staging", "branchName": "staging"}]'
aws amplify get-domain-association --app-id "$APP_ID" --domain-name example.com   # status
```

- Custom domains: Amplify provisions the SSL certificate; you MUST add the CNAME records it returns to DNS for verification.
- Rollback: `git revert HEAD --no-edit && git push origin main` (the push triggers a build), or `aws amplify start-job ... --job-type RELEASE`.
