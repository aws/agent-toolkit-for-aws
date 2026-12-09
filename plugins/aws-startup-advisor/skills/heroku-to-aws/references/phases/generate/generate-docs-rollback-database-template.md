# Database failback section template

> Conditional template, not a fragment. `generate-docs.md` Step 1 reads this file only
> when `has_postgres` is true and renders it in place of the Phase 6 database failback
> placeholder in `MIGRATION_GUIDE.md`.

## Rendering rules

- Resolve every `{{...}}` placeholder and conditional block with `generate-docs.md`'s
  Template Variable Resolution and Conditional Section Rules.
- Render the markdown below without the outer code fence.

````markdown

{{IF migration_approach == "full_cutover"}}
Do **not** run `heroku maintenance:off` before the database failback below has finished: reopening Heroku on a Heroku Postgres that is missing the AWS-side writes discards them silently.
{{ENDIF}}

### Where the primary database is, and how to fail it back

{{IF migration_approach == "interim_cutover_data_first"}}

Since the Phase 2 database handoff, the **AWS database is the single primary**: Heroku dynos reach it over the interim path and AWS compute reaches it inside the VPC. Heroku Postgres is a frozen snapshot from before the handoff. Consequences:

- A DNS rollback at any weight moves no data and needs no database work — both shares were writing to the same database.
- Never drop the AWS database as "the copy": after the handoff it is the live primary, and dropping it deletes every write since the handoff.
- Keep the interim path open (`interim_heroku_ingress_cidrs`, `interim_db_public_access`) and the Heroku Postgres add-on attached-but-idle until the rollback window closes (Interim Database Exposure Step 4; Phase 7). Closing the path is what makes a rollback impossible.

You only need the **database failback** below if you decide to leave the AWS database as well (not just AWS compute).

{{ELSE}}

Until the Phase 5 flip the primary is Heroku Postgres, frozen under `maintenance:on` since Phase 2. After the flip the **AWS database is the primary** and Heroku Postgres is missing every write made since. Rolling DNS back without the failback below silently discards those writes. There is no "accept the gap" shortcut here: either fail the database back, or keep traffic on AWS.

{{ENDIF}}

**Database failback — a full replacement, never a delta merge.** Loading only table data into a database that already holds rows is not a synchronisation: it duplicates or collides on every table that both sides touched. Stop every writer, confirm nothing is still writing, take a complete copy of the current primary, and replace the Heroku side. Heroku Postgres will not accept dropping the database. A restore that only drops objects present in the dump leaves behind a table that exists on Heroku but was removed on AWS, so reset the schema first and stop if restore fails.

1. **Quiesce every writer, and leave them stopped across later applies.** Nothing may write to either database until step 6. `heroku maintenance:on` does not stop worker dynos or Heroku Scheduler one-offs.

   ```bash
   heroku maintenance:on -a {{app_name}}
   # Record the formation, then scale every process type that line prints. Step 6 restores it.
   # A missing type makes ps:scale fail.
   heroku ps:scale -a {{app_name}} | tee heroku-formation-before-failback.txt
   heroku ps:scale web=0 -a {{app_name}}      # repeat once per printed type: worker=0, clock=0, ...
   heroku ps -a {{app_name}}                  # must list no web, worker, clock, or run dynos
   ```

   If the app has the Heroku Scheduler add-on, write down each job's command and schedule, then open it (`heroku addons:open scheduler -a {{app_name}}`) and turn every job off. Step 6 turns those jobs back on. A Scheduler one-off writes during the dump, and `maintenance:on` does not stop it.

   Run the rest of this step from the migration directory. `set -e` stops the block on the first failing command. `kubernetes/` is a sibling of `terraform/`, so the EKS edits stay outside the Terraform subshell.

   ```bash
   set -euo pipefail
   # Persist before any apply. Fargate desired_count is `var.writers_quiesced ? 0 : <formation quantity>`,
   # and an Express Mode service's scaling_target.min_task_count is `var.writers_quiesced ? 0 : …`,
   # so a later apply keeps those services at 0.
   # Leave this true until the next intentional handoff.
   # The assignment is in terraform.tfvars.example for every design, including external DNS and EKS.
   sed -i.bak 's/^writers_quiesced *=.*/writers_quiesced = true/' terraform/terraform.tfvars
   grep -q '^writers_quiesced *= *true$' terraform/terraform.tfvars
   {{IF has_fargate}}
   {{IF has_beanstalk}}
   # A full apply would also restore the Beanstalk environment. Target only ECS services —
   # standard (aws_ecs_service) and Express Mode (aws_ecs_express_gateway_service) alike.
   # The pipe would hide `targets` in a subshell, so read it with process substitution.
   ( cd terraform
     targets=()
     while read -r addr; do
       targets+=("-target=$addr")
     done < <(terraform state list | grep -E '^aws_ecs(_express_gateway)?_service\.')
     if [ "${#targets[@]}" -eq 0 ]; then
       echo "No aws_ecs_service / aws_ecs_express_gateway_service in state — do not apply; a full apply would start Beanstalk writers" >&2
       exit 1
     fi
     terraform apply -input=false "${targets[@]}"
   )
   {{ELSE}}
   ( cd terraform && terraform apply -input=false )
   {{ENDIF}}
   {{IF has_express}}
   # Express Mode: the apply above sets min_task_count to 0 and (wait_for_steady_state = true) returns
   # once the service is steady — but confirm the stop and suspend Application Auto Scaling for the
   # whole handoff, so neither a still-draining task nor a scale-out can write after the check.
   # Express scaling is an Application Auto Scaling scalable target on ecs:service:DesiredCount
   # (https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-work.html, "Application scaling target defaults").
   # One block per Express web app:
   SVC_ARN=$(terraform -chdir=terraform output -raw <app_sanitized>_web_service_arn)
   CLUSTER=$(echo "$SVC_ARN" | cut -d/ -f2); SVC=$(echo "$SVC_ARN" | cut -d/ -f3)
   aws application-autoscaling register-scalable-target --service-namespace ecs \
     --scalable-dimension ecs:service:DesiredCount --resource-id "service/$CLUSTER/$SVC" \
     --suspended-state DynamicScalingInSuspended=true,DynamicScalingOutSuspended=true,ScheduledScalingSuspended=true \
     --region {{target_region}}
   until [ "$(aws ecs describe-services --cluster "$CLUSTER" --services "$SVC" --region {{target_region}} \
     --query 'services[0].[runningCount,pendingCount]' --output text | tr -s '\t' '+' )" = "0+0" ]; do sleep 10; done
   # Step 6 (or the next intentional handoff) re-registers the target with every *Suspended=false.
   {{ENDIF}}
   {{ENDIF}}
   {{IF has_beanstalk}}
   # MinSize cannot be 0 through `elasticbeanstalk update-environment` (the option accepts 1–10000).
   # Drain the environment's Auto Scaling group directly. Do not apply
   # aws_elastic_beanstalk_environment again until the next intentional handoff.
   ENV_ID=$(aws elasticbeanstalk describe-environments --environment-names <env> --region {{target_region}} \
     --query 'Environments[0].EnvironmentId' --output text)
   ASG=$(aws elasticbeanstalk describe-environment-resources --environment-id "$ENV_ID" --region {{target_region}} \
     --query 'EnvironmentResources.AutoScalingGroups[0].Name' --output text)
   aws autoscaling update-auto-scaling-group --auto-scaling-group-name "$ASG" \
     --min-size 0 --max-size 0 --desired-capacity 0 --region {{target_region}}
   test "$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names "$ASG" --region {{target_region}} \
     --query 'AutoScalingGroups[0].DesiredCapacity' --output text)" = "0"
   # Repeat for every Elastic Beanstalk environment, workers included. Do not dump until this is 0.
   {{ENDIF}}
   {{IF has_eks}}
   # `kubectl scale` is undone by the next `kubectl apply` of the generated Deployment.
   # Write replicas: 0 into each Deployment file, then apply those files.
   # The files are kubernetes/ next to terraform/, not terraform/kubernetes/.
   sed -i.bak 's/^  replicas:.*/  replicas: 0/' kubernetes/*-deployment.yaml
   kubectl apply -f kubernetes/
   kubectl get deploy -A    # every app Deployment must show 0/0
   {{ENDIF}}
   ```

   Read both passwords into shell variables, each block on its own (`read -s` takes the terminal; a shell without bracketed paste stops a pasted block at it). Steps 1–3 run in this shell; step 3 `unset`s them.

   ```bash
   printf 'AWS database password: '; read -rs TARGET_DB_PASSWORD; echo
   ```

   ```bash
   printf 'Heroku Postgres password: '; read -rs SOURCE_DB_PASSWORD; echo
   ```

   Confirm the AWS database has no application session before the dump, including idle ones. A draining task whose connection is `idle` can still issue a write after a check that skips that state. Repeat until the query returns zero rows. `rdsadmin` is the only excluded role.

   ```bash
   PGPASSWORD="$TARGET_DB_PASSWORD" psql -h {{TARGET_DB_HOST}} -p {{TARGET_DB_PORT}} \
     -U {{TARGET_DB_USER}} -d {{TARGET_DB_NAME}} -v ON_ERROR_STOP=1 -c \
     "SELECT pid, usename, application_name, state FROM pg_stat_activity WHERE pid <> pg_backend_pid() AND backend_type = 'client backend' AND usename IS DISTINCT FROM 'rdsadmin';"
   ```

2. **Dump the current primary (the AWS database) completely.** Do not dump while the query above still returns rows.

   ```bash
   PGPASSWORD="$TARGET_DB_PASSWORD" pg_dump -h {{TARGET_DB_HOST}} -p {{TARGET_DB_PORT}} -U {{TARGET_DB_USER}} -d {{TARGET_DB_NAME}} -Fc --no-owner --no-acl -f aws_failback_$(date +%Y%m%d_%H%M%S).dump
   ```

3. **Replace the contents of Heroku Postgres.** Dropping the database is not available. Reset `public`, then restore, and stop on the first error. Do not continue to DNS or `maintenance:off` if either command exits non-zero — a table that existed only on Heroku would otherwise survive next to the restored copy.

   ```bash
   PGPASSWORD="$SOURCE_DB_PASSWORD" psql -h {{SOURCE_DB_HOST}} -p {{SOURCE_DB_PORT}} \
     -U {{SOURCE_DB_USER}} -d {{SOURCE_DB_NAME}} -v ON_ERROR_STOP=1 \
     -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
   PGPASSWORD="$SOURCE_DB_PASSWORD" pg_restore -h {{SOURCE_DB_HOST}} -p {{SOURCE_DB_PORT}} \
     -U {{SOURCE_DB_USER}} -d {{SOURCE_DB_NAME}} --exit-on-error --no-owner --no-acl aws_failback_*.dump
   unset SOURCE_DB_PASSWORD TARGET_DB_PASSWORD
   ```

4. **Verify, read-only:** `bash scripts/migrate-postgres.sh --verify` — both sides are quiesced, so the per-table counts must match exactly. A non-zero exit stops the procedure.
{{IF migration_approach == "interim_cutover_data_first"}}
5. **Re-attach Heroku Postgres as `DATABASE`** so `DATABASE_URL` points back at it (use the add-on name you recorded at the handoff; it is still attached as `HEROKU_POSTGRESQL_LEGACY`). Remove the plain `DATABASE_URL` config var first so the attachment can own that name again:

   ```bash
   heroku config:unset DATABASE_URL -a {{app_name}}
   heroku addons:attach <heroku-postgres-addon-name> --as DATABASE -a {{app_name}}
   heroku config:get DATABASE_URL -a {{app_name}} | sed -E 's#://[^@]*@#://<credentials>@#'   # must show a Heroku Postgres host
   # Optional, once DATABASE is attached again (never before — it would be the last attachment):
   # heroku addons:detach HEROKU_POSTGRESQL_LEGACY -a {{app_name}}
   ```

{{ELSE}}
5. Heroku was never repointed: `DATABASE_URL` still names Heroku Postgres. Nothing to re-attach.
{{ENDIF}}
6. **Restore the Heroku formation recorded in step 1, confirm web is ready, send DNS back to Heroku, then — and only then — `heroku maintenance:off`.** Leave `writers_quiesced = true` on AWS until the next intentional handoff.{{IF has_express}} Leave each Express service's Application Auto Scaling target suspended as well; the next intentional handoff re-registers it with `DynamicScalingInSuspended=false,DynamicScalingOutSuspended=false,ScheduledScalingSuspended=false` after `writers_quiesced` goes back to `false`.{{ENDIF}} Turn the Scheduler jobs step 1 wrote down back on. Scale back to `heroku-formation-before-failback.txt`. `heroku ps` must show the web dynos at that quantity, and the health path must answer, before maintenance comes off.

   ```bash
   heroku ps:scale <web=N worker=N ... from heroku-formation-before-failback.txt> -a {{app_name}}
   heroku ps -a {{app_name}}    # web is up at the recorded quantity
   curl -fsS -o /dev/null -w '%{http_code}\n' "https://{{app_name}}.herokuapp.com{{health_check_path}}"
   ```

   {{IF has_route53_dns}}
   {{IF has_beanstalk}}
   Persist `cutover_weight = 0` in `terraform/terraform.tfvars`. Do not `terraform apply -target` the Route 53 records: `aws_route53_record.aws` reads `aws_elastic_beanstalk_environment.*.cname`, so that plan includes the environment whenever one is pending, and applying it starts writers. Change only the weights, with the Route 53 API, then refuse a saved plan that touches the environment:

   ```bash
   set -euo pipefail
   sed -i.bak 's/^cutover_weight *=.*/cutover_weight = 0/' terraform/terraform.tfvars
   grep -q '^cutover_weight *= *0$' terraform/terraform.tfvars
   # List the weighted sets, then UPSERT each one with the same name, type, TTL, and
   # records. Set Weight to 0 on the AWS member and 100 on the Heroku member.
   aws route53 list-resource-record-sets --hosted-zone-id <ZONE_ID> \
     --query "ResourceRecordSets[?SetIdentifier!=null]"
   aws route53 change-resource-record-sets --hosted-zone-id <ZONE_ID> --change-batch file://failback-weights.json
   ( cd terraform && terraform plan -out=failback.tfplan )
   # Do not apply when the plan changes aws_elastic_beanstalk_environment.
   ( cd terraform && terraform show failback.tfplan ) | grep -q 'aws_elastic_beanstalk_environment' \
     && { echo "Plan changes the Beanstalk environment — do not apply it" >&2; exit 1; }
   ```

   {{ELSE}}
   Persist `cutover_weight = 0` in `terraform/terraform.tfvars` and run the plain apply in "DNS back to Heroku". Fargate stays at 0 because `writers_quiesced` is still true.
   {{ENDIF}}
   {{ELSE}}
   At your DNS provider, set each hostname back to its Heroku DNS target. Do not run a full `terraform apply` of an Elastic Beanstalk environment while `writers_quiesced` is true.
   {{ENDIF}}

   Only after DNS answers for Heroku and the health check above succeeded:

   ```bash
   heroku maintenance:off -a {{app_name}}
   ```

````
