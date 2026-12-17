# Generate — Migration Guide EKS Sections (Heroku)

> **Conditional guide template.** The guide worker renders this file into
> `MIGRATION_GUIDE.md` when `has_eks` is true (`generate-guide-worker.md`). The Generate
> worker does not load it: `generate-eks.md` writes `terraform/eks.tf` and `kubernetes/`
> only.

---

## Sections to add to the guide

### 3. MIGRATION_GUIDE.md — EKS Sections

Add these sections after Prerequisites, before Data Migration:

````markdown
## EKS Cluster Setup

1. Apply EKS Terraform:
   ```bash
   cd terraform/
   terraform init
   terraform apply
   ```

2. Configure kubectl access:
   ```bash
   aws eks update-kubeconfig --name heroku-migration-cluster --region <region>
   ```

3. Verify node group readiness:
   ```bash
   kubectl get nodes
   # All nodes should show STATUS: Ready
   ```

4. Verify AWS Load Balancer Controller:
   ```bash
   kubectl get deployment -n kube-system aws-load-balancer-controller
   # Should show AVAILABLE: 1+
   ```

## Deploy Workloads to EKS

When any app resolves to the CNB containerization method, publish its image first. Buildpack (CNB) apps have no Dockerfile, so their image must be published before the Deployments can start. `terraform/ecr.tf` (Phase 1 apply) already created each repository. For every CNB app, before the steps below:

- Publish the image, tagged by commit, to that app's repository (same `pack build … --builder heroku/builder:<tag> --platform linux/amd64 --publish` flow as the Fargate "Build and Push Container Image" step; run it on an x86 host or CI).
- Replace the `:bootstrap` placeholder tag in that app's Deployment files with the published tag. The node role has `AmazonEC2ContainerRegistryReadOnly`, so the pods can pull it. Every process type of the app runs this same image, selected by the Deployment's `command: ["/cnb/process/<process_type>"]`.

```bash
sed -i.bak 's#:bootstrap$#:<git_sha>#' kubernetes/<heroku-app-name>-*-deployment.yaml
```

Do not `kubectl apply` a CNB Deployment while it still points at `:bootstrap`: the pod would sit in `ImagePullBackOff`.

1. Create namespace:
   ```bash
   kubectl apply -f kubernetes/namespace.yaml
   ```

2. Deploy all workloads:
   ```bash
   kubectl apply -f kubernetes/
   ```

3. Verify pods are running:
   ```bash
   kubectl get pods -n <namespace>
   # All pods should show STATUS: Running
   ```

4. Verify load balancer (web services):
   ```bash
   kubectl get svc -n <namespace>
   # EXTERNAL-IP should be provisioned within 2–5 minutes
   ```

5. Turn on TLS before any DNS cutover. The Service already has port 443 targeting 8080 and `aws-load-balancer-ssl-ports: "443"`. Set `service.beta.kubernetes.io/aws-load-balancer-ssl-cert` to the validated ACM certificate ARN, apply the Service, and confirm a listener on 443 exists. The certificate annotation does not add that listener by itself.
   ```bash
   kubectl apply -f kubernetes/<app>-web-service.yaml
   aws elbv2 describe-listeners --load-balancer-arn <arn> --query 'Listeners[?Port==`443`].Port'
   # must print 443 before MIGRATION_GUIDE.md Phase 5 changes any DNS record
   ```

## Configure Pod-to-Service Access

> Include this section ONLY when EKS services coexist with data stores (RDS, ElastiCache, MSK).

1. **IAM Roles for Service Accounts (IRSA):**
   ```bash
   # The OIDC provider was created by Terraform. Create a service account:
   kubectl create serviceaccount <app>-sa -n <namespace>
   kubectl annotate serviceaccount <app>-sa -n <namespace> \
     eks.amazonaws.com/role-arn=arn:aws:iam::<account>:role/<app>-pod-role
   ```

2. **Verify security group rules** (created by Terraform):
   - Pods → RDS on port 5432
   - Pods → ElastiCache on port 6379
   - Pods → MSK on port 9092

3. **Store connection strings in Kubernetes Secrets:**
   ```bash
   kubectl create secret generic db-credentials -n <namespace> \
     --from-literal=DATABASE_URL='postgres://user:pass@rds-endpoint:5432/db'
   ```

4. **Reference secrets in Deployments** (update container env):
   ```yaml
   env:
   - name: DATABASE_URL
     valueFrom:
       secretKeyRef:
         name: db-credentials
         key: DATABASE_URL
   ```
````

**Omit all EKS sections** when the design contains only Fargate-only compute (no EKS services).

### Post-Deployment Enhancements (recommended but not generated)

Include this note at the end of the "Deploy Workloads to EKS" section:

```markdown
> **Recommended next steps (not auto-generated):**
>
> - Add **liveness and readiness probes** to each Deployment. Heroku performs health checks automatically; Kubernetes requires explicit probe configuration for reliable restarts and traffic routing.
> - Consider adding a **Horizontal Pod Autoscaler (HPA)** if your workloads need dynamic scaling. The generated manifests use fixed `replicas` matching your Heroku formation quantity. HPA can replace or supplement this for traffic-driven scaling.
> - Review **resource limits** — the generated limits allow CPU bursting (2× request). Tune after observing actual usage in production.
```
