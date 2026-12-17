# Cloud Native Buildpacks prerequisites section template

> Conditional template, not a fragment. `generate-docs.md` Step 1 reads this file only
> when `has_cnb_app` is true and renders it in place of the Cloud Native Buildpacks
> prerequisites placeholder in `MIGRATION_GUIDE.md`.

## Rendering rules

- Resolve every `{{...}}` placeholder and conditional block with `generate-docs.md`'s
  Template Variable Resolution and Conditional Section Rules.
- Render the markdown below without the outer code fence.

````markdown

### Containerization Prerequisites: Cloud Native Buildpacks (no Dockerfile)

Your buildpack apps are built by Heroku buildpacks today. On AWS they run as container
images, built by the **same buildpacks** through the `pack` CLI and the Heroku builder
image. Nothing about the application changes: same `Procfile`, same dependency files, same
build output. Apps that already ship a Dockerfile (Heroku `container` stack) are not
affected: they keep their Dockerfile and their `docker build` path.

**One-time local check (per buildpack app):**

```bash
# Install pack: https://buildpacks.io/docs/for-platform-operators/how-to/integrate-ci/pack/
pack build {{app_name}}:local --builder heroku/builder:{{cnb_builder_tag}}   # 22 / 24 / 26 to match the app's Heroku stack; 26 is Heroku's recommended builder
docker run --rm -e PORT=8080 -p 8080:8080 {{app_name}}:local                      # the default process: `web`
docker run --rm --entrypoint /cnb/process/worker {{app_name}}:local               # any other Procfile process type
```

This local check builds for your machine's architecture (`heroku/builder:24` and `:26`
are published for both amd64 and arm64; `:22` is amd64 only). The AWS compute for these
apps is x86_64, so every build that **publishes** to ECR (Phase 3 and the deploy workflow)
passes `--platform linux/amd64`. Cross-architecture builds are not supported by
Cloud Native Buildpacks: on an ARM machine that cannot run amd64 containers the flagged
build fails — stop and publish from an x86 machine or from CI (`ubuntu-latest` is amd64)
instead of dropping the flag.

**How process types map:** the image's entrypoint is its default process, `web`. Another
Procfile entry (`worker`, `scheduler`, …) is selected by overriding the **entrypoint** with
`/cnb/process/<process_type>`; a bare container _command_ does not select a process, it is
passed as an argument to `web`. Elastic Beanstalk environments get it through
`Dockerrun.aws.json` `Entrypoint`; ECS task definitions through
`entryPoint = ["/cnb/process/<process_type>"]`; Kubernetes Deployments through `command:`.

**Key differences from Heroku:**

- `PORT` is not injected by the platform. Each web app has exactly one listen port: on
  Elastic Beanstalk it is `eb_application_port_<app_sanitized>_web` (set as the EB `PORT`
  property and as `EB_CONTAINER_PORT`/`ContainerPort` in the deploy workflow); on Fargate
  the task definition sets `PORT=8080` and maps 8080. A worker-only Elastic Beanstalk app
  has no such variable; its bundles carry `ContainerPort` `8080` because the EB Docker
  platform requires one, and nothing listens on it.
- The `release` process type is not run automatically before a deploy; the generated
  workflow does not yet include a release step — run it as a one-off task before cutover
  (see Phase 4) until a release job is added to your pipeline.
- **Build-time config vars.** On Heroku the buildpacks see the app's config vars while they
  compile. `pack` sees none unless you pass them with `--env NAME`, so an app whose build reads
  a private registry token (`NPM_TOKEN`, `BUNDLE_GEMS__*`, `PIP_EXTRA_INDEX_URL`) or whose asset
  compilation reads `RAILS_MASTER_KEY` / `SECRET_KEY_BASE` fails to build, or builds a different
  image, until you list them. Check `heroku config -a {{app_name}}` for those names. Pass **names
  only** (`--env NPM_TOKEN`): `pack` then reads the value from the shell environment, so it
  never appears on the command line or in a log. In CI, add each name to `BUILD_ENV_NAMES` in
  `deploy-eb.yml` and source it from a GitHub secret in the build step's `env:`. Whatever a
  buildpack bakes into the image is readable from the image, so pass only values the running app
  may hold.
- Custom buildpack URLs (`heroku buildpacks:add https://…`) are not known to the Heroku
  builder. For those apps pass `--buildpack <url>` to `pack build`, or fall back to a
  Dockerfile for that app only.
- Images are immutable and tagged by commit; rollbacks redeploy an earlier tag instead of
  `heroku rollback`.

````
