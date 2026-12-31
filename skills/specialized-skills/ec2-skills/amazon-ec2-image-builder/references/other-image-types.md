# Windows, macOS, and container images

The [creating-images.md](creating-images.md) flow (role → components → recipe → infrastructure → build/pipeline) applies to all of these - this file covers only what changes per image type.

## Windows AMIs

- **Base image:** Amazon-managed Windows Server images cover multiple releases (Core and Full, plus SQL and hardened variants). Resolve the name with `aws imagebuilder list-images --owner Amazon --filters "name=platform,values=Windows"` rather than assuming a naming pattern, then reference it with the `x.x.x` wildcard (e.g. `arn:aws:imagebuilder:${region}:aws:image/windows-server-${release}-english-full-base-x86/x.x.x`).
- **Components:** use `--platform Windows`; steps use `ExecutePowerShell` (or `ExecuteBinary`); managed `update-windows` covers OS patching.
- **Reboots:** exit code `3010` is the Windows equivalent of Linux's 194 - same marker-file guard (SKILL.md guardrail). `update-windows` manages its own reboots.
- **Expectations:** build time varies widely with patch load - `update-windows` can dominate, and Sysprep runs automatically before snapshotting. Windows license cost is part of the instance/AMI, nothing extra to configure.

## macOS AMIs

- **Hard prerequisite:** macOS builds run only on EC2 Mac **Dedicated Hosts** - without an allocated host and `tenancy=host` placement, macOS builds cannot launch an instance.
  - Allocate a host: `aws ec2 allocate-hosts --instance-type ${mac_instance_type} --availability-zone ${az} --quantity 1`. List current Mac families with `aws ec2 describe-instance-types --filters "Name=instance-type,Values=mac*"`; the family must match the target architecture. Dedicated Host minimum-allocation billing applies.
  - Set the infrastructure configuration's `placement` to tenancy `host` and target the host. Default to a specific `hostId` (simplest); use a host resource group (`hostResourceGroupArn`, per the AWS docs) when License Manager governs the fleet, or host auto-placement when multiple hosts are pooled. Set one instance type matching the host's family - macOS is an explicit-types case (omission and multi-type resilience don't apply: the instance must place on the Dedicated Host).
- **Base image:** Amazon-managed macOS images - browse with `aws imagebuilder list-images --owner Amazon --filters "name=platform,values=macOS"` and match the host's architecture.
- Components use `--platform macOS` with `ExecuteBash`. Everything else follows the standard flow; budget for long builds and the dedicated-host cost.

## Container images (Docker to ECR)

- **Recipe:** use a container recipe instead of an image recipe. Default the parent to an Amazon-managed Image Builder container image (browse with `aws imagebuilder list-images --owner Amazon --filters "name=type,values=DOCKER"`); a DockerHub or ECR image is acceptable when the user explicitly chooses one. The output goes to an ECR repository you create first (`create-container-recipe` validates it exists and fails with `ResourceNotFoundException` otherwise) - `aws ecr create-repository --repository-name ${ecr_repo} --encryption-configuration encryptionType=KMS,kmsKey=${kms_key_arn} --tags Key=CreatedFor,Value=${name} --region ${region}` (the tag is teardown's evidence the repository was created for this build). A customer-managed key is the production recommendation; drop `,kmsKey=${kms_key_arn}` for the AWS-managed `aws/ecr` key (ECR uses AES-256 if the encryption configuration is omitted entirely):

```bash
aws imagebuilder create-container-recipe --name ${name}-recipe --semantic-version 1.0.0 \
  --container-type DOCKER --parent-image "arn:aws:imagebuilder:${region}:aws:image/amazon-linux-2023-x86-latest/x.x.x" \
  --components "componentArn=${component_arn}" \
  --instance-configuration '{"blockDeviceMappings":[{"deviceName":"/dev/xvda","ebs":{"encrypted":true,"deleteOnTermination":true}}]}' \
  --dockerfile-template-data 'FROM {{{ imagebuilder:parentImage }}}
{{{ imagebuilder:environments }}}
{{{ imagebuilder:components }}}' \
  --target-repository "service=ECR,repositoryName=${ecr_repo}" --region ${region}
```

- **Build instance storage:** the `--instance-configuration` block device mapping encrypts the build instance's working storage - the container counterpart of the AMI recipe's encrypted root volume (creating-images.md step 5).
- **Build role:** container builds are the one case that needs the third managed policy - attach `EC2InstanceProfileForImageBuilderECRContainerBuilds` to the build role (the policy [creating-images.md](creating-images.md) step 3 leaves off for AMI builds).
- **Build and pipeline:** pass `--container-recipe-arn` instead of `--image-recipe-arn` on `create-image`/`create-image-pipeline`; infrastructure and schedules are unchanged. When verifying, the output appears under `outputResources.containers`, not `.amis`.
- **Distribution:** use `containerDistributionConfiguration` (target ECR repositories per Region) in the distribution configuration instead of the AMI settings in [distribution-options.md](distribution-options.md).
- **Scanning:** container scanning runs through Amazon Inspector's ECR integration (enhanced scanning), which must be active in the build Region - a billed, Region-wide account setting; that's the user's decision, not a setup step to auto-fulfill (creating-images.md step 7 has the same rule for `TEST_INSTANCE_CVE`). `--image-scanning-configuration` takes `ecrConfiguration` (`repositoryName`, `containerTags`); without a `repositoryName`, Image Builder creates a shared repository named `image-builder-image-scanning-repository` in the account and scans the output there. `ON_DEMAND_AMI_CVE` is AMI-only ([creating-images.md](creating-images.md) step 7).
