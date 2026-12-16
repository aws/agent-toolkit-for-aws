# Amazon EKS clusters reference

Read all of this before planning any Amazon EKS or Kubernetes write. The public [Connecting an Amazon EKS cluster](https://docs.aws.amazon.com/continuum/latest/userguide/cv-onboard-eks-cluster.html) guide is the source for this contract. All angle-bracket values are placeholders. Keep every prepared file in setup-details' private working directory, as [setup-details](setup-details.md) describes.

## What it adds

The guide describes read-only Kubernetes inventory collection with three elements: a trust-only IAM reader role that the collector can assume and that grants no AWS permissions, an Amazon EKS access entry that maps that role to the Kubernetes group `continuum:readers`, and a read-only RBAC binding for that group that never grants writes and never grants Secrets. Deleting the role or the access entry revokes access. The guide estimates about 10 minutes per cluster.

Offer this only after a collector in the cluster's account is `ACTIVE`, as [collectors.md](collectors.md) describes. The plugin connects only clusters in a collector's account and the environment's Region. Draft the cluster list from the [deployment profile](deployment-profile.md), show `aws eks list-clusters` for each account, and ask the developer to confirm which clusters to connect.

## Prerequisites

The guide requires each of these. Ask the developer to confirm them; check what can be checked:

- access to the Kubernetes collection page in the AWS Continuum console, to create the reader role;
- Amazon EKS administrator permissions in the cluster's account;
- kubectl cluster-admin access to the cluster, checked below;
- the cluster name and Region;
- for a cluster with no public endpoint, a host with a network path to the cluster endpoint from which to run kubectl. If this host has none, stop before the RBAC writes and give the developer the exact files and commands to run from such a host.

Check `kubectl version --client`. The cluster's account identity, from [collectors.md](collectors.md#identities), signs every `aws eks` call, and kubectl uses the same identity.

## The reader role

The guide creates the reader role in the AWS Continuum console, once per account. The plugin does not create this role or write its trust policy. First, with the cluster's account identity, run `aws continuum get-collector --collector-id <collector-id>`. If it shows `kubernetesClusterRoleArn`, use that ARN as `<reader-role-arn>` and skip the console step. Only when the field is absent, ask the developer to do these steps in the cluster's account and tell you when they are done:

1. Open the AWS Continuum console at https://console.aws.amazon.com/continuum/, in the cluster's account and the collector's Region.
2. Open **Collectors**, then the collector `<collector-id>`.
3. On the **Kubernetes collection** tab, turn on Kubernetes collection.
4. Choose **Create default role**, or select an existing reader role.
5. Save. The console creates the role and saves it on the collector; this can take a few minutes.

The public guide words step 2 as **Set up Kubernetes collection**; if the developer sees that label instead, it leads to the same setting.

Never assume the reader role's name. After the console step, run `get-collector` again and use its `kubernetesClusterRoleArn` as `<reader-role-arn>`. If the field is still absent, the console step is not finished: stop, ask the developer to finish it, and never report the cluster as connected.

Then read the role, with the cluster's account identity, where `<reader-role-name>` is the part of `<reader-role-arn>` after its last `/`:

- `aws iam get-role --role-name <reader-role-name>`. If the role is absent, stop for this account and show the collector's `kubernetesClusterRoleArn`.
- `aws iam list-attached-role-policies --role-name <reader-role-name>` and `aws iam list-role-policies --role-name <reader-role-name>`. If either lists a policy, say so; the guide's default role has none.

## Discover each cluster

All reads:

1. `aws eks describe-cluster --name <cluster>`. Record `status`, `accessConfig.authenticationMode`, `resourcesVpcConfig.endpointPublicAccess` and `resourcesVpcConfig.endpointPrivateAccess`. Plan nothing for a cluster that is not `ACTIVE`.
2. Skip this step when `authenticationMode` is `CONFIG_MAP`: the guide requires `API` or `API_AND_CONFIG_MAP` for access entries, so the plan creates the entry after the mode change. Otherwise `aws eks list-access-entries --cluster-name <cluster>`. If `<reader-role-arn>` is listed, `aws eks describe-access-entry --cluster-name <cluster> --principal-arn <reader-role-arn>`.
3. Write a kubeconfig for this cluster in the private working directory: `aws eks update-kubeconfig --name <cluster> --kubeconfig <kubeconfig>`, adding `--profile` when one is selected. Its context is the cluster ARN. Never write the developer's own kubeconfig. Run every kubectl command as `AWS_IGNORE_CONFIGURED_ENDPOINT_URLS=true kubectl --kubeconfig <kubeconfig> --context <cluster-arn> ...`, so the AWS CLI that the kubeconfig runs for a token inherits the variable. When a profile is selected, also unset any inherited `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN` for kubectl: the AWS CLI uses them ahead of the profile that the kubeconfig names.
4. `kubectl auth whoami -o json` must show the ARN that STS returned for the cluster's account identity, as `status.userInfo.username` or in `status.userInfo.extra.arn`. Otherwise kubectl signs as another identity; stop for this cluster. If kubectl or the cluster does not support `kubectl auth whoami`, run `aws sts get-caller-identity` with the profile and environment that the kubeconfig's `exec` entry uses, and check the same ARN. Run no kubectl write until this check passes.
5. `kubectl auth can-i '*' '*' --all-namespaces` must print `yes`. Otherwise the cluster-admin prerequisite is missing; stop for this cluster.
6. Draft which of Cilium, Istio (and each istiod revision), ingress-nginx and Envoy Gateway the cluster runs, and in which namespaces, from `kubectl get crd -o name` and the names and namespaces only of Deployments and DaemonSets (`kubectl get deployments,daemonsets --all-namespaces -o custom-columns=NAMESPACE:.metadata.namespace,NAME:.metadata.name`). Ask the developer to confirm or correct the draft. To find each ingress-nginx controller's ConfigMap, the guide gives this command, which prints the controller's namespace and the value of its `--configmap` argument (`namespace/name`; `$(POD_NAMESPACE)` means the controller's own namespace):

    ```bash
    kubectl get deployments,daemonsets,statefulsets -A \
      -o jsonpath='{range .items[*]}{.metadata.namespace}{" "}{.spec.template.spec.containers[*].command}{" "}{.spec.template.spec.containers[*].args}{"\n"}{end}' \
      | sed -nE 's/^([^ ]*) .*--configmap(=|",")([^"]*).*/\1 \3/p'
    ```

    To find the Envoy Gateway ConfigMap, it gives this command, using the Helm chart's Deployment name:

    ```bash
    kubectl get deployment envoy-gateway --namespace <envoy-gateway-namespace> \
      -o jsonpath='{.spec.template.spec.containers[*].args}{" "}{.spec.template.spec.volumes[*].configMap.name}{"\n"}'
    ```

    Confirm each ConfigMap to grant with `kubectl get configmap <name> --namespace <namespace> -o name`, which prints only its name. Never print ConfigMap data or any Secret.
7. `kubectl get clusterrole continuum-reader -o json` and `kubectl get clusterrolebinding continuum-reader-binding -o json`, and the same for the Role and RoleBinding of each [ConfigMap grant](#configmap-grants) that step 6 decided, with `--namespace <namespace>`. `NotFound` means the object is new. For each ingress-nginx controller, the get above reads the plugin's own pair, `continuum-reader-ingress-nginx-<configmap-name>`; if that pair is missing, also get the Role and RoleBinding that the guide names `continuum-reader-ingress-nginx`, in the controller's namespace, which a cluster set up by hand from the guide may have. If both equal the controller's pair under the guide's name, compared as [Writes](#writes-for-each-cluster) compares objects, the controller's grant is present: plan nothing for it. Otherwise leave them unchanged and plan the controller's own pair.

## Writes for each cluster

Each cluster is its own write set under the setup skill's safety-contract item 5, in this order:

1. **Authentication mode, only when `authenticationMode` is `CONFIG_MAP`.** The guide requires `API` or `API_AND_CONFIG_MAP`. Skip this step in either of those modes.

    ```bash
    aws eks update-cluster-config --name <cluster> --access-config authenticationMode=API_AND_CONFIG_MAP
    ```

    The plan must say that the authentication mode changes in one direction only, so this change cannot be undone. Wait with a bounded read-only loop on `aws eks describe-update --name <cluster> --update-id <update-id>` until its status is `Successful`; stop on `Failed` or `Cancelled`.
2. **Access entry.** If the cluster has no access entry for `<reader-role-arn>`:

    ```bash
    aws eks create-access-entry --cluster-name <cluster> --principal-arn <reader-role-arn> --kubernetes-groups continuum:readers --type STANDARD
    ```

    An existing entry needs no write only when `aws eks describe-access-entry --cluster-name <cluster> --principal-arn <reader-role-arn>` shows type `STANDARD` and `kubernetesGroups` exactly `["continuum:readers"]`, and `aws eks list-associated-access-policies --cluster-name <cluster> --principal-arn <reader-role-arn>` lists no policy. EKS grants an associated access policy, such as `AmazonEKSClusterAdminPolicy`, and every other group's RBAC in addition to `continuum:readers`, and the verification below checks only that group. Stop and report any other existing entry for that role, with its extra groups and policies; never update or replace it.
3. **Read-only RBAC.** For each of the [manifest](#read-only-rbac-manifest)'s two objects that discovery found missing, write that object's document exactly, unchanged, to its own file `<object.yaml>`, then `kubectl create -f <object.yaml>`.
4. **ConfigMap grants.** For each object of the [ConfigMap grants](#configmap-grants) for this cluster that discovery found missing, write its document to its own file `<object.yaml>`, then `kubectl create -f <object.yaml>`.

For steps 3 and 4, an object that discovery found is not replaced: write only missing objects, and only with `kubectl create`, which fails with `AlreadyExists` instead of changing an object. If it fails that way, the object appeared after discovery: write nothing for it and compare it as below. For each object that discovery found, compare the `kubectl get <kind> <name> -o json` response with its document, both parsed, as the [resource-policy step](collectors.md#grant-another-account) compares parsed statements: `rules` for a ClusterRole or Role, `roleRef` and `subjects` for a binding, and, for each, that every label in its document is present with the same value (other labels, such as ones deployment tools add, do not count as a difference). An equal object needs no write. Never update one that differs: write nothing for it, report the cluster as not connected, show the difference, and give the developer the guide's command, `kubectl apply -f <object.yaml>`, to run themselves if they choose. Read each created object back with `kubectl get <kind> <name> -o yaml`, adding `--namespace <namespace>` for a Role or RoleBinding.

## Read-only RBAC manifest

Copied from the guide. It creates the `continuum-reader` ClusterRole and binds it to the `continuum:readers` group; a comment above each rule says what it is for.

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: continuum-reader
  labels:
    app.kubernetes.io/managed-by: continuum-k8s-collection
rules:
  # Core API group (list-only; secrets deliberately excluded).
  - apiGroups: [""]
    resources:
      - pods
      - services
      - nodes
      - namespaces
      - serviceaccounts
    verbs: ["get", "list", "watch"]

  # Workloads, and the objects that link each pod to its workload.
  - apiGroups: ["apps"]
    resources:
      - deployments
      - statefulsets
      - daemonsets
      - replicasets
      - controllerrevisions
    verbs: ["get", "list", "watch"]
  - apiGroups: ["batch"]
    resources: ["jobs"]
    verbs: ["get", "list", "watch"]

  # Core networking and policy, and each Service's endpoints.
  - apiGroups: ["networking.k8s.io"]
    resources: ["ingresses", "ingressclasses", "networkpolicies"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["discovery.k8s.io"]
    resources: ["endpointslices"]
    verbs: ["get", "list", "watch"]

  # AWS Load Balancer Controller target group bindings (CRD).
  - apiGroups: ["elbv2.k8s.aws"]
    resources: ["targetgroupbindings"]
    verbs: ["get", "list", "watch"]

  # Amazon VPC CNI network policy endpoints, and the EKS
  # ClusterNetworkPolicies and ApplicationNetworkPolicies they
  # resolve (CRD).
  - apiGroups: ["networking.k8s.aws"]
    resources:
      - policyendpoints
      - clusterpolicyendpoints
      - clusternetworkpolicies
      - applicationnetworkpolicies
    verbs: ["get", "list", "watch"]

  # RBAC.
  - apiGroups: ["rbac.authorization.k8s.io"]
    resources: ["roles", "rolebindings", "clusterroles", "clusterrolebindings"]
    verbs: ["get", "list", "watch"]

  # Admission webhooks.
  - apiGroups: ["admissionregistration.k8s.io"]
    resources: ["mutatingwebhookconfigurations", "validatingwebhookconfigurations"]
    verbs: ["get", "list", "watch"]

  # Kubernetes Gateway API (CRD). The wildcard grants read-only access
  # (get, list, and watch) to every kind in the Gateway API group, so when the
  # collector starts to read a new Gateway API kind, such as
  # BackendTLSPolicy, you don't need to re-apply this role. The get and
  # list verbs return each object with its status, which its controller
  # writes, so reading status needs no further rule.
  - apiGroups: ["gateway.networking.k8s.io"]
    resources: ["*"]
    verbs: ["get", "list", "watch"]

  # Gateway API controllers' policies, route filters, and proxy
  # parameters (CRD): Envoy Gateway, kgateway, and NGINX Gateway
  # Fabric. A policy can authenticate or refuse a route's requests,
  # or put another load balancer in front of the gateway.
  - apiGroups: ["gateway.envoyproxy.io"]
    resources:
      - securitypolicies
      - clienttrafficpolicies
      - backendtrafficpolicies
      - envoyextensionpolicies
      - envoypatchpolicies
      - httproutefilters
      - envoyproxies
    verbs: ["get", "list", "watch"]
  - apiGroups: ["gateway.kgateway.dev"]
    resources:
      - trafficpolicies
      - httplistenerpolicies
      - listenerpolicies
      - gatewayparameters
    verbs: ["get", "list", "watch"]
  - apiGroups: ["gateway.nginx.org"]
    resources:
      - accesspolicies
      - clientsettingspolicies
      - proxysettingspolicies
      - ratelimitpolicies
      - upstreamsettingspolicies
      - snippetspolicies
      - wafpolicies
      - payloadprocessors
      - externalloadbalancers
      - authenticationfilters
      - observabilitypolicies
      - nginxproxies
    verbs: ["get", "list", "watch"]

  # CNI network policies (CRD), and the Cilium per-node settings,
  # which can turn enforcement on for some nodes.
  - apiGroups: ["cilium.io"]
    resources:
      - ciliumnetworkpolicies
      - ciliumclusterwidenetworkpolicies
      - ciliumnodeconfigs
    verbs: ["get", "list", "watch"]
  - apiGroups: ["crd.projectcalico.org"]
    resources: ["globalnetworkpolicies", "networkpolicies"]
    verbs: ["get", "list", "watch"]

  # Istio service mesh (CRD).
  - apiGroups: ["security.istio.io"]
    resources: ["authorizationpolicies", "peerauthentications", "requestauthentications"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["networking.istio.io"]
    resources:
      - virtualservices
      - destinationrules
      - gateways
      - serviceentries
      - sidecars
      - envoyfilters
    verbs: ["get", "list", "watch"]
  - apiGroups: ["install.istio.io"]
    resources: ["istiooperators"]
    verbs: ["get", "list", "watch"]
  # Istio extensions: only the kinds that change what a gateway
  # proxy does with a request.
  - apiGroups: ["extensions.istio.io"]
    resources: ["wasmplugins", "trafficextensions"]
    verbs: ["get", "list", "watch"]

  # Kubernetes cluster network policies (CRD): AdminNetworkPolicies,
  # BaselineAdminNetworkPolicies, and the ClusterNetworkPolicies
  # that replace both.
  - apiGroups: ["policy.networking.k8s.io"]
    resources: ["adminnetworkpolicies", "baselineadminnetworkpolicies", "clusternetworkpolicies"]
    verbs: ["get", "list", "watch"]

  # Kyverno cluster policies (CRD). Only these: other Kyverno kinds,
  # such as update requests, can hold copies of the objects that
  # admission was asked about.
  - apiGroups: ["kyverno.io"]
    resources: ["clusterpolicies"]
    verbs: ["get", "list", "watch"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata:
  name: continuum-reader-binding
  labels:
    app.kubernetes.io/managed-by: continuum-k8s-collection
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: ClusterRole
  name: continuum-reader
subjects:
  - apiGroup: rbac.authorization.k8s.io
    kind: Group
    name: continuum:readers # MUST match the access entry group.
```

## ConfigMap grants

The guide grants `get` on a few ConfigMaps by name, each in its own namespace, with a Role and RoleBinding; no other ConfigMap is readable. Always grant `amazon-vpc-cni` with this pair, copied from the guide:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: continuum-reader-vpc-cni
  namespace: kube-system
  labels:
    app.kubernetes.io/managed-by: continuum-k8s-collection
rules:
  - apiGroups: [""]
    resources: ["configmaps"]
    resourceNames: ["amazon-vpc-cni"]
    verbs: ["get"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: continuum-reader-vpc-cni
  namespace: kube-system
  labels:
    app.kubernetes.io/managed-by: continuum-k8s-collection
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: continuum-reader-vpc-cni
subjects:
  - apiGroup: rbac.authorization.k8s.io
    kind: Group
    name: continuum:readers
```

For each controller the developer confirmed in discovery, add the same Role and RoleBinding pair, separated by `---`, changing only the name, namespace and `resourceNames` from this table. Leave out a controller the cluster does not run. RBAC matches names exactly, so list `istio-<revision>` for each istiod revision.

| Name | Namespace | `resourceNames` | Grant it if |
|---|---|---|---|
| `continuum-reader-cilium` | the Cilium agent's namespace, usually `kube-system` | `cilium-config` | the cluster runs Cilium |
| `continuum-reader-istio` | the namespace where istiod runs | `istio`, and `istio-<revision>` for each revision | the cluster runs Istio |
| `continuum-reader-ingress-nginx-<configmap-name>`, named after the controller's ConfigMap so that each controller's pair has its own name | the namespace before the `/` in the controller's `--configmap` value | the name after the `/` (`ingress-nginx-controller` with the Helm chart) | the cluster runs ingress-nginx; one pair per controller |
| `continuum-reader-envoy-gateway` | the Envoy Gateway namespace, `envoy-gateway-system` by default | the ConfigMap mounted at the controller's `--config-path` (`envoy-gateway-config` with the Helm chart) | the cluster runs Envoy Gateway |

The guide says that until a ConfigMap is granted, collection still completes, but the cluster's snapshot is marked degraded and results that depend on that ConfigMap are reported as undecided. Say so for each ConfigMap left out.

## Verify

From the cluster-admin context, first run `kubectl api-resources -o name` and keep its output. Then run the guide's checks below, leaving out each `list` check whose resource (the text after `list `) is not in that output: its custom resource definition is not installed, kubectl cannot check it and prints `no`, and the grant takes effect if it is installed later. Report those resources as not installed. Each check you run must print `yes`; run the ConfigMap checks with each name and namespace granted, and leave out ones not granted.

```bash
kubectl auth can-i list nodes --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list gatewayclasses.gateway.networking.k8s.io --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list referencegrants.gateway.networking.k8s.io --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list tcproutes.gateway.networking.k8s.io --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list securitypolicies.gateway.envoyproxy.io --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list trafficpolicies.gateway.kgateway.dev --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list snippetspolicies.gateway.nginx.org --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list externalloadbalancers.gateway.nginx.org --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list replicasets.apps --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list ingressclasses.networking.k8s.io --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list endpointslices.discovery.k8s.io --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list targetgroupbindings.elbv2.k8s.aws --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list policyendpoints.networking.k8s.aws --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list clusterpolicyendpoints.networking.k8s.aws --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list clusternetworkpolicies.networking.k8s.aws --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list applicationnetworkpolicies.networking.k8s.aws --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list adminnetworkpolicies.policy.networking.k8s.io --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list virtualservices.networking.istio.io --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list authorizationpolicies.security.istio.io --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list wasmplugins.extensions.istio.io --as-group=continuum:readers --as=continuum-check
kubectl auth can-i get configmaps/amazon-vpc-cni --namespace kube-system --as-group=continuum:readers --as=continuum-check
kubectl auth can-i get configmaps/cilium-config --namespace <cilium-namespace> --as-group=continuum:readers --as=continuum-check
kubectl auth can-i get configmaps/istio --namespace <istio-namespace> --as-group=continuum:readers --as=continuum-check
kubectl auth can-i get configmaps/<ingress-nginx-configmap> --namespace <ingress-nginx-namespace> --as-group=continuum:readers --as=continuum-check
kubectl auth can-i get configmaps/<envoy-gateway-configmap> --namespace <envoy-gateway-namespace> --as-group=continuum:readers --as=continuum-check
```

Each of these must print `no`:

```bash
kubectl auth can-i list secrets --as-group=continuum:readers --as=continuum-check
kubectl auth can-i list configmaps --as-group=continuum:readers --as=continuum-check
kubectl auth can-i get configmaps/amazon-vpc-cni --namespace default --as-group=continuum:readers --as=continuum-check
```

Then `aws eks describe-access-entry --cluster-name <cluster> --principal-arn <reader-role-arn>` must show `continuum:readers`. If some resources are forbidden, check that the access entry and the binding both use `continuum:readers`. Report a cluster as connected only when the collector's `kubernetesClusterRoleArn` names the role the access entry maps, no RBAC object that discovery found differs from its document, and every check above passes. These checks impersonate the `continuum:readers` group; the collector's next collection is the first time the reader role itself reads the cluster. Report each cluster's authentication mode before and after, the access entry, every RBAC object created or found unchanged, each ConfigMap left out, and the verification results. Show each write's undo from setup-details' [rollback table](setup-details.md#rollback). The reader role itself is the developer's console resource: deleting it in IAM also revokes access.
