---
key: elasticbeanstalk
name: AWS Elastic Beanstalk
kind: compute
modes: container, not_available
---

The emulator accepts applications and environments. The preview runs the application as a container beside the emulator.

Not verified by hand beyond the limit noted below. The rest stands on the published scores alone.

## Conditions

- The application has a Dockerfile, or the migration's generated deploy workflow builds it with a named Cloud Native Buildpacks builder (see preview.md, section 4). An application with neither is `not_available`: do not invent its build.

## Limits

- The environment's platform, deployment policy and managed updates are not exercised.
- Seen in a rehearsal (v1.0.1504): an environment that sets an option in the `aws:elasticbeanstalk:application:environmentsecrets` namespace is rejected with `ConfigurationValidationException ... Unknown configuration setting`, and whatever depends on the environment is then blocked. This is a gap in the emulator's option list, not evidence about the Terraform.
