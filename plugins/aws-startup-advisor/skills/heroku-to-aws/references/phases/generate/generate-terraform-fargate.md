---
_fragment: terraform-fargate
_of_phase: generate
_contributes:
  - terraform/compute.tf
---

# Fargate and ALB Terraform (`compute.tf`)

> Conditional fragment. Load only when `aws-design.json` has a service with
> `aws_service` containing "Fargate" or `aws_service == "ALB"`. Produces `compute.tf`.
> It holds Step 6 of the Terraform steps and runs after `generate-terraform.md`
> (Steps 0 to 5.5).

---

## Step 6: Generate `compute.tf`

For each service in `aws-design.json` where `aws_service` is "Fargate" or "ALB":

**Normalize `aws_config.ecs_mode` first.** A Fargate entry with no `ecs_mode` key (a design saved before Express Mode existed, reused by the decide-complete resume path) is treated as `"standard"`: its task definition, `aws_ecs_service`, `load_balancer` block, and ALB entry are emitted exactly as before. Never error on the missing key and never default it to `"express"`. Every `ecs_mode == "standard"` test below is satisfied by an absent key.

### ECS Cluster

```hcl
# ECS Cluster for migrated Heroku applications
resource "aws_ecs_cluster" "main" {
  name = "${var.project_name}-${var.environment}"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-cluster"
  }
}
```

### CloudWatch Log Groups (per Fargate service)

```hcl
resource "aws_cloudwatch_log_group" "app" {
  name              = "/ecs/${var.project_name}-${var.environment}/<process_type>"
  retention_in_days = <preferences.json.operational.log_retention_days || 30>

  tags = {
    Name        = "${var.project_name}-${var.environment}-<process_type>-logs"
    HerokuApp   = "<heroku_app>"
    ProcessType = "<process_type>"
  }
}
```

### Fargate Task Definitions

Generate one task definition per formation entry in `aws-design.json`:

```hcl
# Fargate Task Definition — <heroku_app>:<process_type>
# Heroku source: <dyno_type> dyno, quantity <desired_count>
resource "aws_ecs_task_definition" "<app_sanitized>_<process_type>" {
  family                   = "${var.project_name}-${var.environment}-<process_type>"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = <aws_config.task_cpu>
  memory                   = <aws_config.task_memory>
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  container_definitions = jsonencode([{
    name  = "<process_type>"
    # {{IF app_containerization_method == "cnb_heroku_builder"}}
    # The pack-built image lives in the repository ecr.tf declares (Step 5.5). A variable
    # cannot reference a resource, so the URL is composed here and only the tag is an input.
    # Until the first image is published (var.image_tag_<app_sanitized> == "", first apply)
    # the task definition points at the never-pulled bootstrap tag and the service below
    # runs zero tasks; MIGRATION_GUIDE.md Phase 3 sets the tag and applies again.
    image = "${aws_ecr_repository.<app_name>.repository_url}:${coalesce(var.image_tag_<app_sanitized>, "bootstrap")}"
    # A pack-built image selects its process type through the entrypoint, never through
    # the command (which only adds arguments to the default web process). PORT is not
    # injected by Fargate; set it to the port the mapping below exposes (web only).
    entryPoint  = ["/cnb/process/<process_type>"]
    environment = [{ name = "PORT", value = "8080" }] # web only; omit for workers
    # {{ELSE}}
    image = var.<container_image_variable>
    # {{ENDIF}}
    portMappings = [
      {
        containerPort = <port: 8080 for web, omit for workers>
        hostPort      = <port: 8080 for web, omit for workers>
        protocol      = "tcp"
      }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.<ref>.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "<process_type>"
      }
    }
    essential = true
  }])

  tags = {
    Name        = "${var.project_name}-${var.environment}-<process_type>-task"
    HerokuApp   = "<heroku_app>"
    ProcessType = "<process_type>"
  }
}
```

**Task definition rules:**

- `cpu` and `memory` come from `aws_config.task_cpu` and `aws_config.task_memory` (mapped from Dyno Type Table)
- `portMappings` included only for `web` process types (port 8080 default)
- Workers, clock, and custom process types: no `portMappings`. Release process types are run-once hooks and should not be generated as persistent services.
- Container image, Dockerfile apps: `image = var.container_image_<app_sanitized>_<process_type>` (placeholder image at generation time)
- Container image, CNB apps (`app_containerization_method == "cnb_heroku_builder"`, Step 5.5 § "Containerization method per app"): `image = "${aws_ecr_repository.<app_name>.repository_url}:${coalesce(var.image_tag_<app_sanitized>, "bootstrap")}"` — the repository from `ecr.tf`, the tag from the per-app `image_tag_<app_sanitized>` variable (Step 2; the commit SHA the build published, `""` until then). `bootstrap` is the documented first-apply placeholder: ECS registers the task definition without pulling, and the service's `desired_count` is 0 while the variable is empty, so the placeholder is never run. Do not declare a `container_image_*` variable for a CNB app: a `variable` default cannot reference `aws_ecr_repository`.
- CNB apps also get `entryPoint = ["/cnb/process/<process_type>"]` on every container and `environment = [{ name = "PORT", value = "8080" }]` on the `web` container only; never set `command` to the process type. Dockerfile apps get neither.

### Fargate Services

```hcl
# Fargate Service — <heroku_app>:<process_type>
resource "aws_ecs_service" "<app_sanitized>_<process_type>" {
  name            = "${var.project_name}-${var.environment}-<process_type>"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.<app_sanitized>_<process_type>.arn
  # ECS Exec is the `heroku run bash` equivalent (MIGRATION_GUIDE.md § Day-to-day commands).
  # It needs the ssmmessages permissions that aws_iam_role_policy.ecs_task_exec grants
  # the task role in security.tf (Step 5).
  enable_execute_command = true
  # 0 while var.writers_quiesced is true, so a later apply (DNS rollback, a repair)
  # cannot restart tasks that Phase 6 scaled to zero. Set the variable back to false
  # only at the next intentional handoff.
  desired_count   = var.writers_quiesced ? 0 : <aws_config.desired_count>
  # {{IF app_containerization_method == "cnb_heroku_builder"}} — replace the line above:
  # also 0 until the first image is published and image_tag_<app_sanitized> is set
  # (MIGRATION_GUIDE.md Phase 1 creates the repository, Phase 3 publishes and sets the tag).
  desired_count   = (var.writers_quiesced || var.image_tag_<app_sanitized> == "") ? 0 : <aws_config.desired_count>
  # {{ENDIF}}
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = <private_subnet_references>
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = false
  }

  # Load balancer block included ONLY for web process types
  load_balancer {
    target_group_arn = aws_lb_target_group.<app_sanitized>_web.arn
    container_name   = "web"
    container_port   = 8080
  }

  # {{IF release_strategy == "blue_green"}}  (web process types only)
  deployment_controller {
    type = "CODE_DEPLOY"
  }
  deployment_maximum_percent         = 200
  deployment_minimum_healthy_percent = 100

  lifecycle {
    # CodeDeploy owns the task definition revision and the active target group after the first apply.
    ignore_changes = [task_definition, load_balancer]
  }
  # {{ENDIF}}

  depends_on = [aws_lb_listener.https]

  tags = {
    Name        = "${var.project_name}-${var.environment}-<process_type>-svc"
    HerokuApp   = "<heroku_app>"
    ProcessType = "<process_type>"
  }
}
```

**Service rules:**

- `desired_count` from `aws_config.desired_count` (maps directly from Heroku formation quantity, 0–100)
- CNB apps (`app_containerization_method == "cnb_heroku_builder"`): `desired_count` is also 0 while `var.image_tag_<app_sanitized>` is `""` — the first apply creates the repository and the service with no running tasks; the designed count takes effect on the apply that sets the tag (Step 2 § "First deployment"). Emit exactly one `desired_count` line per service.
- `load_balancer` block included ONLY when `aws_config.load_balancer == true` (web process types) AND `aws_config.ecs_mode == "standard"` (an absent `ecs_mode` is `standard`); an `express` web formation is emitted by the Express Mode section below instead of this service
- Workers, clock, and custom processes: omit `load_balancer` block and `depends_on`. Release process types are skipped because they are run-once hooks.
- `assign_public_ip = false` — tasks run in private subnets behind NAT
- **Deployment strategy follows `preferences.design_constraints.release_strategy`** (absent → `canary`). The provider defaults are controller `ECS` with a rolling update, so a non-rolling choice must be emitted, not assumed:
  - `rolling` → no `deployment_controller` block (controller `ECS`, rolling update). Nothing else to add.
  - `blue_green` (web process types) → `deployment_controller { type = "CODE_DEPLOY" }` plus the `lifecycle.ignore_changes` above, and the **CodeDeploy blue/green set** below (second target group, test listener, CodeDeploy application, deployment group, and role). The ECS rolling controller is never emitted for a `blue_green` web formation. Workers have no load balancer, so CodeDeploy blue/green does not apply to them: they stay on the rolling controller and `generation-warnings.json` records `"release_strategy blue_green applies to web formations; <app>:<process_type> deploys with a rolling update"`.
  - `canary` on a **standard** web formation (Express Mode was ruled out by `ecs_mode_reason`, e.g. `route53_cutover`, `task_size`, `private_space`) → the service deploys with the rolling controller, and `generation-warnings.json` records `"<app>:web requested canary releases; Express Mode was not selected (<ecs_mode_reason>), so the standard ECS service deploys with a rolling update"`. The README's compute section repeats that line. A canary request is never silently downgraded.

**CodeDeploy blue/green set (`release_strategy == "blue_green"`, standard web formations only):**

```hcl
# Blue/green — <heroku_app>:web (release_strategy == "blue_green")
resource "aws_lb_target_group" "<app_sanitized>_web_green" {
  name        = "${var.project_name}-${var.environment}-<app_sanitized>-tg-green"
  port        = 8080
  protocol    = "HTTP"
  vpc_id      = <vpc_id_reference>
  target_type = "ip"

  health_check {
    enabled             = true
    healthy_threshold   = 3
    unhealthy_threshold = 3
    timeout             = 5
    interval            = 30
    path                = "/"
    matcher             = "200-399"
  }
}

resource "aws_lb_listener" "<app_sanitized>_web_test" {
  load_balancer_arn = aws_lb.<app_sanitized>_web.arn
  port              = 8443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = <same certificate reference as aws_lb_listener.https below>

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.<app_sanitized>_web_green.arn
  }
}

# Admit CodeDeploy test traffic on the ALB. Emitted once per design alongside the
# first blue/green block; a second blue/green web app reuses this variable. The 8443
# ingress itself lives INLINE in aws_security_group.alb (Step 5, `{{IF has_blue_green}}`):
# that group already owns inline 80/443 rules, and the provider forbids mixing inline
# rules with standalone aws_security_group_rule on the same group.
variable "codedeploy_test_cidrs" {
  description = "CIDRs allowed to reach the CodeDeploy test listener (port 8443) during blue/green validation. Operator / CI egress addresses only; 0.0.0.0/0 is rejected."
  type        = list(string)
  validation {
    condition     = length(var.codedeploy_test_cidrs) > 0 && !contains(var.codedeploy_test_cidrs, "0.0.0.0/0")
    error_message = "codedeploy_test_cidrs must list at least one specific CIDR; 0.0.0.0/0 is not permitted for the test listener."
  }
}

# Shared CodeDeploy service role. Emitted ONCE per design (with the first blue/green
# block); every later blue/green deployment group references the same address.
resource "aws_iam_role" "codedeploy_ecs" {
  name = "${var.project_name}-${var.environment}-codedeploy-ecs"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "codedeploy.amazonaws.com"
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "codedeploy_ecs" {
  role       = aws_iam_role.codedeploy_ecs.name
  policy_arn = "arn:aws:iam::aws:policy/AWSCodeDeployRoleForECS"
}

resource "aws_codedeploy_app" "<app_sanitized>_web" {
  compute_platform = "ECS"
  name             = "${var.project_name}-${var.environment}-<app_sanitized>-web"
}

resource "aws_codedeploy_deployment_group" "<app_sanitized>_web" {
  app_name               = aws_codedeploy_app.<app_sanitized>_web.name
  deployment_group_name  = "${var.project_name}-${var.environment}-<app_sanitized>-web"
  service_role_arn       = aws_iam_role.codedeploy_ecs.arn
  deployment_config_name = "CodeDeployDefault.ECSAllAtOnce"

  deployment_style {
    deployment_option = "WITH_TRAFFIC_CONTROL"
    deployment_type   = "BLUE_GREEN"
  }

  blue_green_deployment_config {
    deployment_ready_option {
      action_on_timeout = "CONTINUE_DEPLOYMENT"
    }
    terminate_blue_instances_on_deployment_success {
      action                           = "TERMINATE"
      termination_wait_time_in_minutes = 5
    }
  }

  auto_rollback_configuration {
    enabled = true
    events  = ["DEPLOYMENT_FAILURE"]
  }

  ecs_service {
    cluster_name = aws_ecs_cluster.main.name
    service_name = aws_ecs_service.<app_sanitized>_web.name
  }

  load_balancer_info {
    target_group_pair_info {
      prod_traffic_route {
        listener_arns = [aws_lb_listener.https.arn]
      }
      test_traffic_route {
        listener_arns = [aws_lb_listener.<app_sanitized>_web_test.arn]
      }
      target_group {
        name = aws_lb_target_group.<app_sanitized>_web.name
      }
      target_group {
        name = aws_lb_target_group.<app_sanitized>_web_green.name
      }
    }
  }

  depends_on = [aws_iam_role_policy_attachment.codedeploy_ecs]
}
```

`aws_iam_role.codedeploy_ecs`, its policy attachment, and `variable "codedeploy_test_cidrs"` are design-wide: emit them exactly once (with the first `blue_green` web app) and let any further `blue_green` web app's block reference them, so a two-app design never declares the same address twice. The 8443 test-listener ingress is the `{{IF has_blue_green}}` inline block inside `aws_security_group.alb` (Step 5), never a standalone `aws_security_group_rule` on that group. The per-app resources (`_web_green` target group, `_web_test` listener, CodeDeploy app and deployment group) carry `<app_sanitized>` in BOTH the Terraform address and the AWS name (`-<app_sanitized>-tg-green`, `-<app_sanitized>-web`): two web apps sharing `project_name`/`environment` must not request the same AWS name. The README's "Deploying with CodeDeploy" note tells the user that image updates go through `aws deploy create-deployment` with an `appspec.yaml`, not `terraform apply`.

### Express Mode web services (`aws_config.ecs_mode == "express"`)

**Express Mode never receives a CNB app.** Its `image = var.<container_image_variable>` line needs a `container_image_*` variable, which a CNB app (`app_containerization_method == "cnb_heroku_builder"`) never declares: its image comes from `aws_ecr_repository.<app>.repository_url` and `var.image_tag_<app>`, with `desired_count` 0 until the tag is set. Design therefore records `ecs_mode: "standard"` with `ecs_mode_reason: "cnb_image"` for CNB web formations, and they take the standard ECS service path above. If a saved design carries `ecs_mode: "express"` for a CNB app, do not emit this block for it: emit the standard task definition, service and ALB instead and tell the user to re-run Design.
For a Fargate entry with `aws_config.ecs_mode == "express"`, emit the following **instead of** the task definition, `aws_ecs_service`, and ALB resources above (the log group and the `ecs_execution` / `ecs_task` IAM roles from Step 5 are still emitted). Every reference below resolves to a resource this skill emits: the infrastructure role carries its own inline `jsonencode` trust policy like the other ECS roles in Step 5 (there is no `data.aws_iam_policy_document.ecs_assume` in this skill), the task security group is `aws_security_group.app` from Step 5 (there is no `aws_security_group.ecs_tasks`), and the infrastructure role's managed policy is the documented `service-role/` ARN.

```hcl
# ECS Express Mode — shared infrastructure role. Emitted ONCE per design (with the first
# Express entry); every Express service references the same address.
resource "aws_iam_role" "ecs_infrastructure_express" {
  name = "${var.project_name}-${var.environment}-ecs-express-infra"

  # Express Mode's infrastructure role is assumed by the ECS service principal, not ecs-tasks.
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "ecs.amazonaws.com"
      }
    }]
  })

  tags = {
    Name = "${var.project_name}-${var.environment}-ecs-express-infra"
  }
}

resource "aws_iam_role_policy_attachment" "ecs_infrastructure_express" {
  role       = aws_iam_role.ecs_infrastructure_express.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices"
}

# ECS Express Mode — <heroku_app>:web (one block per Express entry)
# Heroku source: <dyno_type> dyno, quantity <desired_count>
resource "aws_ecs_express_gateway_service" "<app_sanitized>_web" {
  service_name            = "${var.project_name}-${var.environment}-<app_sanitized>-web"
  cluster                 = aws_ecs_cluster.main.name
  # Make apply block until the service is steady, so an apply with writers_quiesced=true
  # returns only once running+pending tasks are 0 (not merely once the service is ACTIVE).
  wait_for_steady_state   = true
  execution_role_arn      = aws_iam_role.ecs_execution.arn
  task_role_arn           = aws_iam_role.ecs_task.arn
  infrastructure_role_arn = aws_iam_role.ecs_infrastructure_express.arn
  cpu                     = "<aws_config.task_cpu>"
  memory                  = "<aws_config.task_memory>"
  cpu_architecture        = "<aws_config.cpu_architecture>"
  health_check_path       = "/"

  primary_container {
    image          = var.<container_image_variable>
    container_port = 8080
    aws_logs_configuration {
      log_group = aws_cloudwatch_log_group.app.name
    }
  }

  network_configuration {
    # Express Mode derives the ALB scheme from the subnets: public subnets -> internet-facing ALB
    # and public task IPs; private subnets -> internal ALB. A Heroku web dyno is internet-facing,
    # so an Express web formation uses the PUBLIC subnets (the one documented exception to the
    # private-subnet rule — see Express Mode rules). Private Space designs never reach this block.
    subnets         = <public_subnet_references>
    security_groups = [aws_security_group.app.id]
  }

  scaling_target {
    # 0 while var.writers_quiesced is true, the same freeze the standard aws_ecs_service applies
    # through desired_count (Express maps desired count onto min_task_count). A later apply keeps
    # it at 0 until the variable is set back to false.
    min_task_count            = var.writers_quiesced ? 0 : <aws_config.desired_count>
    max_task_count            = <max(aws_config.desired_count * 2, 2)>
    auto_scaling_metric       = "AVERAGE_CPU"
    auto_scaling_target_value = 60
  }

  depends_on = [aws_iam_role_policy_attachment.ecs_infrastructure_express]

  tags = {
    Name      = "${var.project_name}-${var.environment}-<app_sanitized>-web"
    HerokuApp = "<heroku_app>"
  }
}

output "<app_sanitized>_web_endpoint" {
  description = "AWS-provided HTTPS endpoint URL for the Express Mode service (already includes the https:// scheme)"
  value       = aws_ecs_express_gateway_service.<app_sanitized>_web.ingress_paths[0].endpoint
}

output "<app_sanitized>_web_service_arn" {
  description = "ECS service ARN of the Express Mode service (for describe-services during the Phase 6 writer freeze)"
  value       = aws_ecs_express_gateway_service.<app_sanitized>_web.service_arn
}
```

**Express Mode rules:**

- Requires `hashicorp/aws ~> 6.71` in `main.tf` (`aws_ecs_express_gateway_service` from 6.23.0, `cpu_architecture` from 6.71.0; a `~> 5.80` pin cannot select it, so Step 1 must switch the pin when this section emits). `cpu` must be 256–4096 and `memory` 512–8192; Design already routes larger tasks to `standard`.
- No `aws_lb`, target group, or listener is emitted for this service — Express Mode provisions and manages them (one ALB shared by up to 25 Express services per VPC). That managed ALB is internet-facing and this pack attaches **no WAF web ACL** to it (its ARN is not a Terraform-managed resource here), which departs from the "every internet-facing ALB" rule in tf-best-practices § Internet-facing ALB. For every Express web formation, append a `generation-warnings.json` entry with `"reason": "express_alb_no_waf"` and the recommendation to associate `aws_wafv2_web_acl.app` (its ARN is `terraform output waf_web_acl_arn`; Step 5 emits the ACL whenever an Express web formation exists) with the Express-managed ALB after the first apply (`aws wafv2 associate-web-acl --web-acl-arn <waf_web_acl_arn> --resource-arn <ALB ARN from the ECS console>`), and repeat the note in `README.md` (generate-docs.md Step 2, "Express Mode ALBs carry no WAF"). Deployments are canary; `release_strategy` other than `canary` means Design chose `standard`.
- A custom domain is not wired by Terraform here. `dns_strategy == "route53"` forces `standard` at Design time so `dns.tf` keeps a Terraform-owned ALB to alias. For `external` DNS the guide's manual branch (`generate-docs.md` Phase 5, `target_kind == "express"`) adds the hostname and certificate to the Express listener and CNAMEs the hostname to the `<app_sanitized>_web_endpoint` host.
- **Writer freeze:** `scaling_target.min_task_count` is `var.writers_quiesced ? 0 : …`, so the Express service honors the same `writers_quiesced` variable as the standard `aws_ecs_service` (Express maps the service's desired count onto `min_task_count`) and stays at 0 across later applies until the variable is set back to `false`. `wait_for_steady_state = true` makes that apply block until the service is steady, so it returns only when running and pending tasks are 0 rather than when the service is merely `ACTIVE`. `max_task_count` keeps its normal value: target tracking has no metric data from zero running tasks, so it cannot scale out from 0, and neither the ECS API reference nor the provider documents 0 as an accepted `maxTaskCount`. The guide's Phase 6 failback (`generate-docs.md`) still verifies the stop explicitly — `aws ecs describe-services` on each `<app_sanitized>_web_service_arn` must report `runningCount` and `pendingCount` of 0 — and suspends the service's Application Auto Scaling scalable target (`aws application-autoscaling register-scalable-target --suspended-state`) for the duration of the handoff, so neither a draining task nor a scaling action can write to the database after the check.
- **Names:** `service_name` and the `Name` tag carry `<app_sanitized>`; two Express web apps in one cluster must not request the same ECS service name. `aws_iam_role.ecs_infrastructure_express` and its attachment are emitted once per design, not once per Express entry.
- **Subnets and scheme ([Express Mode network defaults](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-work.html#express-service-network-defaults)):** public subnets give an internet-facing ALB with `assignPublicIp` on the tasks; private subnets give an internal ALB. Heroku web dynos are internet-facing, so the Express block places tasks in the **public** subnets. This is the single accepted deviation from the `tf-best-practices` "Fargate tasks run in private subnets" rule: ingress to the task is still only the Express-created ALB security group on port 8080, and the deviation is recorded in `generation-warnings.json` (`"<app>:web — ECS Express Mode places tasks in public subnets to provision an internet-facing ALB"`) and the README. A design whose web tasks must stay in private subnets (Private Space, § 3D restricted inbound rules) is `standard` at Design time (`ecs_mode_reason: "private_space"`), never Express.
- The ALB security group is created by Express Mode. `aws_security_group.app` is passed as the task security group so the database, cache, and messaging SGs that already admit `aws_security_group.app` keep working; when any Express entry exists, Step 5 adds one ingress rule to `aws_security_group.app` for port 8080 from the VPC CIDR (`aws_vpc.main.cidr_block`) so the Express-managed ALB can reach the tasks.

### Application Load Balancer (standard-mode web process types only)

Generate ALB resources only when `aws-design.json` contains ALB service entries:

```hcl
# Application Load Balancer — <heroku_app> web traffic
# Heroku source: web dyno routing
resource "aws_lb" "<app_sanitized>_web" {
  name               = "${var.project_name}-${var.environment}-alb"
  internal           = <false for internet-facing, true for internal>
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]
  subnets            = <public_subnet_references>

  tags = {
    Name      = "${var.project_name}-${var.environment}-alb"
    HerokuApp = "<heroku_app>"
  }
}

resource "aws_lb_target_group" "<app_sanitized>_web" {
  name        = "${var.project_name}-${var.environment}-tg"
  port        = 8080
  protocol    = "HTTP"
  vpc_id      = <vpc_id_reference>
  target_type = "ip"

  health_check {
    enabled             = true
    healthy_threshold   = 3
    unhealthy_threshold = 3
    timeout             = 5
    interval            = 30
    path                = "/"
    protocol            = "HTTP"
    matcher             = "200-399"
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-tg"
  }
}

# WAF web ACL — emitted per tf-best-practices § Internet-facing ALB (reference HCL there):
# three AWS managed rule groups in block mode. Heroku's router had no WAF; this is added protection.
# When this ALB entry carries aws_config.trusted_ip_ranges, associate aws_wafv2_web_acl.app_restricted_<n>
# (the ACL for that range list, Step 5: priority-0 block on NOT the trusted ip_set, default allow)
# instead of the shared ACL — that is the Trusted IP Ranges equivalent (design-mapping 3D.1).
# Omit this association for an internal ALB (scheme: internal).
resource "aws_wafv2_web_acl_association" "<app_sanitized>_web" {
  resource_arn = aws_lb.<app_sanitized>_web.arn
  web_acl_arn  = aws_wafv2_web_acl.app.arn   # or aws_wafv2_web_acl.app_restricted_<n>.arn
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.<app_sanitized>_web.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  # {{IF has_route53_dns}}
  certificate_arn   = aws_acm_certificate_validation.app.certificate_arn
  # {{ELSE}}
  certificate_arn   = var.acm_certificate_arn
  # {{ENDIF}}

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.<app_sanitized>_web.arn
  }
}

resource "aws_lb_listener" "http_redirect" {
  load_balancer_arn = aws_lb.<app_sanitized>_web.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "redirect"
    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}

# {{IF NOT has_route53_dns}}
variable "acm_certificate_arn" {
  description = "ARN of the ACM certificate for HTTPS listener"
  type        = string
  # TODO: Provide your ACM certificate ARN
}
# {{ENDIF}}
```

**ALB rules:**

- `scheme` from `aws_config.scheme` in `aws-design.json` (default: "internet-facing")
- HTTP listener always redirects to HTTPS
- TLS 1.3 policy for new deployments
- Health check path defaults to `/` (user should customize)
- ACM certificate: when `dns.tf` is emitted (`has_route53_dns`), the listener uses the certificate `dns.tf` issues and validates; otherwise `var.acm_certificate_arn` with a TODO marker
