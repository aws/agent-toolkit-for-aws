# Reference: monitoring and alarms for Amazon MQ for RabbitMQ (on request only)

> Loaded from [SKILL.md](../SKILL.md) only when the user asks about monitoring or alarms. It is
> not a step of validate or cutover. Every statement comes from a public AWS page, quoted and
> checked 2026-10-19 (see the "Dated snapshots" rule in SKILL.md). Read the pages if you can.

Cite the full URL of the AWS page next to every claim, as each bullet below does; never "AWS
guidance" or the date alone in place of the link.

In every answer from this file, always state plainly that Amazon MQ for RabbitMQ creates no CloudWatch alarms
in the user's account (section 1), and cite [RabbitMQ metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-logging-monitoring.html)
for each claim that per-queue metrics on RabbitMQ 4 come from Prometheus (RabbitMQ 4.2 and
later; section 5).

## Contents

1. Who sets up alarms
2. Memory
3. Disk
4. Cluster and node metrics
5. Per-queue metrics on RabbitMQ 4
6. When a memory or disk alarm fires
7. What AWS does not publish

## 1. Who sets up alarms

- Amazon MQ for RabbitMQ creates no CloudWatch alarms in the user's account. Every alarm the developer guide
  describes is one the user can set up: "We recommend regularly monitoring CloudWatch metrics
  and alarms for your Amazon MQ for RabbitMQ broker", and "You can set up CloudWatch alarms for
  when your broker approaches resource limits or experiences performance degradation"
  ([network resilience and monitoring](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-network-resilience.html)).
  For how to create one, the guide points to CloudWatch's "Create or Edit a CloudWatch Alarm"
  ([logging and monitoring](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/security-logging-monitoring.html)).
- "CloudWatch metrics for Amazon MQ are automatically polled from the broker and then pushed to
  CloudWatch every minute" ([logging and monitoring](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/security-logging-monitoring.html)).
- The memory and disk thresholds that trigger RabbitMQ's own alarms are set by the service:
  "Amazon MQ manages these thresholds and you cannot modify them"
  ([memory and disk alarms](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html#rabbitmq-memory-disk-thresholds)).

## 2. Memory

- "`RabbitMQMemUsed` and `RabbitMQMemLimit`: Monitor memory usage to prevent memory alarms that
  can block message publishing" ([network resilience and monitoring](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-network-resilience.html)).
- When `RabbitMQMemUsed` exceeds `RabbitMQMemLimit`, the broker raises a high memory alarm and
  "will block all clients that are publishing messages". The page lists `MessageCount`,
  `QueueCount`, `ConnectionCount`, `ChannelCount`, `ConsumerCount` and `PublishRate` as the
  metrics to diagnose it ([high memory alarm](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/troubleshooting-action-required-codes-rabbitmq-memory-alarm.html)).
- AWS gives no percentage to alarm at. The user picks a level that leaves time to act before
  `RabbitMQMemUsed` reaches `RabbitMQMemLimit`.

## 3. Disk

- "`RabbitMQDiskFree` and `RabbitMQDiskFreeLimit`: Monitor disk usage to avoid disk space issues
  that can cause broker failures" ([network resilience and monitoring](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-network-resilience.html)).
- The configurable-storage guidance reviews about two weeks of the metric: "No action needed:
  RabbitMQDiskFree remains well above RabbitMQDiskFreeLimit with more than 10 GB of headroom";
  "Consider upgrading: RabbitMQDiskFree is trending downward and only approximately 5 GB remains
  above RabbitMQDiskFreeLimit". This is a rule of thumb for adding storage, not an alarm
  definition. "If any node goes under the limit, all nodes block incoming messages. Consumers
  can still drain messages" ([configurable storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-configurable-storage.html)).

## 4. Cluster and node metrics

- "For cluster deployments, also monitor node-specific metrics to identify node-specific issues"
  ([network resilience and monitoring](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-network-resilience.html)).
- On a cluster, broker-level resource metrics "represent the aggregate of all three RabbitMQ
  nodes", so a per-node problem is visible only in the node-level metrics, which are "Available
  for RabbitMQ 4.2 and above" ([RabbitMQ metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-logging-monitoring.html)).

## 5. Per-queue metrics on RabbitMQ 4

- "If you use RabbitMQ version 4.x brokers, you can no longer use the Queue and VirtualHost
  dimensions. To query per-queue metrics, use the Prometheus endpoint instead"
  ([RabbitMQ metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-logging-monitoring.html)).
  "For RabbitMQ brokers, CloudWatch monitors only the first 500 destinations, ordered by number
  of consumers" ([logging and monitoring](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/security-logging-monitoring.html)).
- Prometheus metrics are available for RabbitMQ 4.2 and later; AWS recommends "Prometheus for
  unaggregated monitoring" and a scrape period of "60 seconds or longer"
  ([Prometheus metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-prometheus-metrics.html)).
  The security-group rule for the scrape ports is in [SKILL.md](../SKILL.md) (Security
  considerations).

## 6. When a memory or disk alarm fires

- The broker reports an action-required code (`RABBITMQ_MEMORY_ALARM` or `RABBITMQ_DISK_ALARM`)
  ([action required codes](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/troubleshooting.html)).
- "The disk alarm is cluster-wide", "Amazon MQ will not restart a broker experiencing a disk
  alarm", and the user should "monitor the RabbitMQDiskFree and RabbitMQDiskFreeLimit Amazon
  CloudWatch metrics to confirm the broker exits the alarm state"
  ([disk limit alarm](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/troubleshooting-action-required-codes-disk-limit-alarm.html)).
- Follow the fixes on the [high memory alarm](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/troubleshooting-action-required-codes-rabbitmq-memory-alarm.html)
  and [disk limit alarm](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/troubleshooting-action-required-codes-disk-limit-alarm.html)
  pages rather than restating them.

## 7. What AWS does not publish

Say this plainly: AWS gives one numeric CloudWatch alarm threshold for Amazon MQ for RabbitMQ,
`FederationLinksCount` dropping to 0 or below your baseline, for brokers that use federation
([metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-logging-monitoring.html)).
It advises memory and disk alarms (sections 2 and 3) without numbers, and gives none for CPU,
connections, channels or queue depth; the disk-headroom figures in section 3 are a storage rule
of thumb, not an alarm. The CloudWatch recommended-alarms page has no Amazon MQ
section ([recommended alarms](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Best_Practice_Recommended_Alarms_AWS_Services.html)).
Any other threshold the user sets is their own choice; name it as such, and never present another
number as AWS guidance.
