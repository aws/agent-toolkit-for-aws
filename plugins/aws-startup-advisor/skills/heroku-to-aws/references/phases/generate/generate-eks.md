---
_fragment: eks-generate
_of_phase: generate
_contributes:
  - terraform/eks.tf
  - kubernetes/
---

# EKS Generate Phase

> Conditional generation fragment. Fires (gate in its prose) only when
> `aws-design.json` contains `aws_service: "EKS"`. When active, it produces the EKS
> Terraform + kubernetes/ manifests; otherwise the Fargate generation path applies
> and this fragment is skipped.

---

## Generated Artifacts

### 1. `terraform/eks.tf`

Generate EKS cluster Terraform:

**Node group selection:**

- If `design.eks_cluster.node_group_type == "managed"` → emit ONLY the `aws_eks_node_group` resource block below. Do NOT emit the self-managed resources.
- If `design.eks_cluster.node_group_type == "self-managed"` → emit ONLY the `aws_launch_template` + `aws_autoscaling_group` + `aws_security_group` blocks below. Do NOT emit `aws_eks_node_group`.
- **Never emit both.** The design specifies exactly one node group type.

```hcl
# EKS Cluster
resource "aws_eks_cluster" "main" {
  name     = "<cluster_name>"
  role_arn = aws_iam_role.eks_cluster.arn
  version  = "<kubernetes_version>"

  vpc_config {
    subnet_ids         = [<subnet references from VPC design>]
    security_group_ids = [aws_security_group.eks_cluster.id]
  }

  depends_on = [
    aws_iam_role_policy_attachment.eks_cluster_policy,
    aws_iam_role_policy_attachment.eks_vpc_resource_controller,
  ]
}

# IAM Role for EKS Cluster
resource "aws_iam_role" "eks_cluster" {
  name = "<cluster_name>-cluster-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = { Service = "eks.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "eks_cluster_policy" {
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSClusterPolicy"
  role       = aws_iam_role.eks_cluster.name
}

resource "aws_iam_role_policy_attachment" "eks_vpc_resource_controller" {
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSVPCResourceController"
  role       = aws_iam_role.eks_cluster.name
}

# IAM Role for Node Group
resource "aws_iam_role" "eks_nodes" {
  name = "<cluster_name>-node-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "eks_worker_node_policy" {
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSWorkerNodePolicy"
  role       = aws_iam_role.eks_nodes.name
}

resource "aws_iam_role_policy_attachment" "eks_cni_policy" {
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKS_CNI_Policy"
  role       = aws_iam_role.eks_nodes.name
}

resource "aws_iam_role_policy_attachment" "eks_container_registry" {
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly"
  role       = aws_iam_role.eks_nodes.name
}

# Managed Node Group (when node_group_type = "managed")
resource "aws_eks_node_group" "general" {
  cluster_name    = aws_eks_cluster.main.name
  node_group_name = "general"
  node_role_arn   = aws_iam_role.eks_nodes.arn
  subnet_ids      = [<subnet references>]
  instance_types = [<from design>]
  # AL2023_x86_64_STANDARD, or AL2023_ARM_64_STANDARD when the instance type is Graviton.
  # Never an AL2_* type: EKS stopped publishing Amazon Linux 2 AMIs on 2025-11-26.
  ami_type = "<ami_type>"
  scaling_config {
    desired_size = <from design>
    max_size     = <from design>
    min_size     = <from design>
  }
}

# Self-Managed Node Group (when node_group_type = "self-managed")
# Use this path when design specifies eks-managed preference (full K8s control)
# Nodes run the EKS-optimized Amazon Linux 2023 AMI. EKS stopped publishing Amazon Linux 2
# AMIs on 2025-11-26 and never published them for Kubernetes 1.33 or later, so the AL2
# SSM parameter does not exist for a current version. AL2023 boots with nodeadm, which
# reads a NodeConfig document from user data instead of running /etc/eks/bootstrap.sh;
# the cluster endpoint, CA and service CIDR are required because nodeadm does not call
# DescribeCluster.
resource "aws_launch_template" "eks_nodes" {
  name_prefix   = "<cluster_name>-node-"
  instance_type = <from design instance_types[0]>
  image_id      = data.aws_ssm_parameter.eks_ami.value
  user_data = base64encode(<<-EOF
    ---
    apiVersion: node.eks.aws/v1alpha1
    kind: NodeConfig
    spec:
      cluster:
        name: ${aws_eks_cluster.main.name}
        apiServerEndpoint: ${aws_eks_cluster.main.endpoint}
        certificateAuthority: ${aws_eks_cluster.main.certificate_authority[0].data}
        cidr: ${aws_eks_cluster.main.kubernetes_network_config[0].service_ipv4_cidr}
  EOF
  )
  # IMDSv2 enforcement — security baseline, always applied (generate-terraform.md Step 1.5, EKS launch-template rider).
  # Hop limit 1 is intentionally stricter than the account default 2 in baseline.tf.
  # instance_metadata_tags stays disabled: EC2 rejects launches whose instance tag keys contain
  # "/" when tags are exposed through IMDS, and the kubernetes.io/cluster/<name> tag below is
  # required for node discovery. nodeadm reads its NodeConfig from user data, not from tags.
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    http_endpoint               = "enabled"
    instance_metadata_tags      = "disabled"
  }

  network_interfaces {
    security_groups = [aws_security_group.eks_nodes.id]
  }

  tag_specifications {
    resource_type = "instance"
    tags = {
      "kubernetes.io/cluster/${aws_eks_cluster.main.name}" = "owned"
    }
  }
}

# <arch> is x86_64, or arm64 when design instance_types[0] is a Graviton type (a family
# whose name ends in "g" before the size, such as m6g, m7g, c7g, r6g, t4g).
data "aws_ssm_parameter" "eks_ami" {
  name = "/aws/service/eks/optimized-ami/<kubernetes_version>/amazon-linux-2023/<arch>/standard/recommended/image_id"
}
resource "aws_autoscaling_group" "eks_nodes" {
  name                = "<cluster_name>-nodes"
  desired_capacity    = <from design desired_size>
  max_size            = <from design max_size>
  min_size            = <from design min_size>
  vpc_zone_identifier = [<subnet references>]

  launch_template {
    id      = aws_launch_template.eks_nodes.id
    version = "$Latest"
  }

  tag {
    key                 = "kubernetes.io/cluster/${aws_eks_cluster.main.name}"
    value               = "owned"
    propagate_at_launch = true
  }
}

resource "aws_security_group" "eks_nodes" {
  name_prefix = "<cluster_name>-nodes-"
  vpc_id      = <vpc_id reference>

  # Allow all traffic from the cluster security group
  ingress {
    from_port       = 0
    to_port         = 0
    protocol        = "-1"
    security_groups = [aws_security_group.eks_cluster.id]
  }

  # Allow node-to-node communication
  ingress {
    from_port = 0
    to_port   = 0
    protocol  = "-1"
    self      = true
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# OIDC Provider for IRSA
data "tls_certificate" "eks" {
  url = aws_eks_cluster.main.identity[0].oidc[0].issuer
}

resource "aws_iam_openid_connect_provider" "eks" {
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = [data.tls_certificate.eks.certificates[0].sha1_fingerprint]
  url             = aws_eks_cluster.main.identity[0].oidc[0].issuer
}

# AWS Load Balancer Controller
resource "helm_release" "aws_lb_controller" {
  name       = "aws-load-balancer-controller"
  repository = "https://aws.github.io/eks-charts"
  chart      = "aws-load-balancer-controller"
  namespace  = "kube-system"
  version    = "1.8.0"

  set {
    name  = "clusterName"
    value = aws_eks_cluster.main.name
  }

  set {
    name  = "serviceAccount.create"
    value = "true"
  }

  set {
    name  = "serviceAccount.annotations.eks\\.amazonaws\\.com/role-arn"
    value = aws_iam_role.aws_lb_controller.arn
  }
}

# Security Group for EKS cluster API endpoint
resource "aws_security_group" "eks_cluster" {
  name_prefix = "<cluster_name>-cluster-"
  vpc_id      = <vpc_id reference>

  # Restrict API access to VPC CIDR (tighten further for production)
  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = [<vpc_cidr_block>]  # e.g. "10.0.0.0/16" from VPC design
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}
```

**If data stores exist in the design**, add security group rules for pod-to-service communication:

- Pod → RDS: port 5432
- Pod → ElastiCache: port 6379
- Pod → MSK: port 9092

### 2. `kubernetes/` Directory

Generate Kubernetes manifests:

**`kubernetes/namespace.yaml`** (one per unique heroku_app):

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: <heroku-app-name>
  labels:
    app.kubernetes.io/managed-by: heroku-migration
```

**`kubernetes/<app>-<process-type>-deployment.yaml`** (one per formation):

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: <process-type>
  namespace: <heroku-app-name>
  labels:
    app: <process-type>
    app.kubernetes.io/name: <process-type>
    app.kubernetes.io/part-of: <heroku-app-name>
spec:
  replicas: <quantity>
  selector:
    matchLabels:
      app: <process-type>
  template:
    metadata:
      labels:
        app: <process-type>
    spec:
      containers:
      - name: <process-type>
        image: <placeholder-image>  # CNB app (generate-terraform.md Step 5.5): <AWS_ACCOUNT_ID>.dkr.ecr.<region>.amazonaws.com/<project_name>/<heroku-app-name>:bootstrap
        resources:
          requests:
            cpu: "<from aws-design.json: aws_config.resources.requests.cpu>"
            memory: "<from aws-design.json: aws_config.resources.requests.memory>"
          limits:
            cpu: "<from aws-design.json: aws_config.resources.limits.cpu>"
            memory: "<from aws-design.json: aws_config.resources.limits.memory>"
        env:
        - name: PORT
          value: "8080"  # Heroku injects $PORT dynamically; 8080 is the default here. If your app binds to a different port, update this value and the containerPort/targetPort to match.
        - name: DATABASE_URL
          valueFrom:
            secretKeyRef:
              name: <heroku-app-name>-config
              key: DATABASE_URL
              optional: true
        - name: REDIS_URL
          valueFrom:
            secretKeyRef:
              name: <heroku-app-name>-config
              key: REDIS_URL
              optional: true
        ports:
        - containerPort: 8080  # Matches PORT env var; only for web processes
```

**`kubernetes/<app>-web-service.yaml`** (only for web process types):

```yaml
apiVersion: v1
kind: Service
metadata:
  name: web
  namespace: <heroku-app-name>
  annotations:
    service.beta.kubernetes.io/aws-load-balancer-type: "external"
    service.beta.kubernetes.io/aws-load-balancer-scheme: "internet-facing"
    service.beta.kubernetes.io/aws-load-balancer-target-type: "ip"
    alb.ingress.kubernetes.io/target-type: "ip"
    # TLS is terminated on 443 only. The certificate annotation does not add a listener;
    # the Service must declare port 443. Fill the ARN before DNS cutover (generate-docs.md Phase 5).
    service.beta.kubernetes.io/aws-load-balancer-ssl-ports: "443"
    # service.beta.kubernetes.io/aws-load-balancer-ssl-cert: "<acm certificate ARN>"
spec:
  type: LoadBalancer
  selector:
    app: web
  ports:
  - name: http
    port: 80
    targetPort: 8080
    protocol: TCP
  - name: https
    port: 443
    targetPort: 8080
    protocol: TCP
```

### 3. MIGRATION_GUIDE.md — EKS Sections

This fragment does not write them. The guide worker renders them from
`generate-docs-eks-template.md` after the Generate worker returns (`generate.md` § Guide
worker).

---

## Terraform Validation

After generating `eks.tf`, the combined Terraform in `terraform/` must pass `terraform validate`. If validation fails, log the error to `generation-warnings.json` and continue.

## Helm Provider Requirement

When `eks.tf` is generated, add the Helm provider to `main.tf`:

```hcl
terraform {
  required_providers {
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.12"
    }
  }
}

provider "helm" {
  kubernetes {
    host                   = aws_eks_cluster.main.endpoint
    cluster_ca_certificate = base64decode(aws_eks_cluster.main.certificate_authority[0].data)
    exec {
      api_version = "client.authentication.k8s.io/v1beta1"
      args        = ["eks", "get-token", "--cluster-name", aws_eks_cluster.main.name]
      command     = "aws"
    }
  }
}
```
