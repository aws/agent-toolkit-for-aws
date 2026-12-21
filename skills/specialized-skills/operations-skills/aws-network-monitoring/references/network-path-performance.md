# Is it the AWS network or my workload?

Three sources answer this, for different traffic: Infrastructure Performance (AWS-measured latency between and within AZs and Regions), Performance Monitor (the paths your VPCs use) and Network Flow Monitor (your workload's own traffic). The comparison table is in [monitoring-recommendations.md](monitoring-recommendations.md). Pick by the question, and say which one you used.

Network Synthetic Monitor (`networkmonitor`) is a different service: probes you configure, for example to on-premises. It is not an answer to any of these.

## Infrastructure Performance

AWS-measured network latency between Regions, between AZs and within an AZ, with a health status per data point, independent of any VPC. It needs no monitor, agent or subscription. For AZs use AZ IDs (`use1-az1`), not names (`us-east-1a`): names map to different physical AZs in different accounts, so convert them with `describe-availability-zones`. Only the `p50` statistic and `aggregate-latency` are supported (confirm current statistics in the API reference), and an unsupported statistic returns an empty list, not an error.

- It is not about the customer's own traffic.
- It excludes paths through VPC networking resources, so a clean reading does not clear a workload's own paths. Only a monitor covers those.

## Performance Monitor

Monitors track the paths a chosen set of VPCs actually use, ranked by impact score (None, Low, Medium, High). They need no software agents, only a monitor whose scope covers those VPCs, and share their scope with Network Flow Monitor. It has no probes and no on-premises destinations.

- Impact score: a score for each path, built from the packet loss and latency that AWS network telemetry measures (not from your own packets). It compares the path with all other paths right now, to see whether it is an outlier, and with its own recent history, to see whether it is behaving abnormally. The two are combined into one score that maps to a level: None (0), Low (25), Medium (65) or High (95). Impact is reported only when degradation lasts across consecutive data points. A path that is always noisy does not raise false alarms, a path that suddenly degrades scores high, and a path that degrades along with many others, which points to an AWS event, scores high too.
- API: `create-performance-monitor`, `list-performance-monitors`, `update-performance-monitor`. To read the top paths, start a query with `start-query-performance-monitor` (the only query type is `TOP_PATHS`), poll `get-query-status-performance-monitor`, then call `get-query-results-performance-monitor`.
- Per path it publishes `ImpactScore` (the value above), `RoundTripTimeMs`, `RoundTripTimeP95Ms`, `BytesIn` and `BytesOut`. There is no packet-loss metric and no monitor-level metric, so alarms are set per path.
- Paths to AWS services such as S3 and DynamoDB are covered too, not only AZ-to-AZ and Region-to-Region.
- A new monitor shows no paths for 20 to 30 minutes while paths initialize. An empty view then does not mean no degradation.
- A high impact score means AWS detected degradation on a path the traffic uses. It does not prove a workload was affected. Check application metrics and Network Flow Monitor agent data to confirm.
- For cross-Region or cross-account traffic, the destination account-Region pair must be in the monitor's scope, or the view has no AZ detail.

## Network Flow Monitor data

- Which workloads are worst: workload insights top contributors for all workloads (needs a scope) or monitor top contributors for one monitor. Metrics are `TIMEOUTS` (retransmission timeouts), `RETRANSMISSIONS` and `DATA_TRANSFERRED`. `ROUND_TRIP_TIME` exists only in the monitor family.
- Is it the AWS network: each monitor publishes `HealthIndicator` in `AWS/NetworkFlowMonitor`, 100 when AWS detected a network issue and 0 when not. 0 means no AWS issue was detected for the flows that monitor covers. It does not prove the workload is the cause.
- A monitor covers a flow only if the source is in its local resources and the destination in its remote resources. With no covering monitor, say Network Flow Monitor can't answer, recommend one with the VPC or subnet as local resources, and offer to create it with approval.
- No scope means nothing to query. A new scope has no data until agents publish into it.
