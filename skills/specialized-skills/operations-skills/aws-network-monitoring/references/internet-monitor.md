# Internet Monitor

## Internet weather (global internet health)

`aws internetmonitor list-internet-events` returns AWS's global view of internet
health (the Internet Weather Map). It needs no monitor and does not depend on the
account: the list is the same from every Region and account, so one call is enough.
It covers active events and events resolved in about the last 24 hours, each typed
availability or performance. Report both the active and the recently resolved events,
and say resolved events go back about 24 hours only.

These events do not show whether the customer's own users are affected. That takes
an Internet Monitor monitor on their resources, whose events come from
`list-health-events`. Creating one changes the account, so get the customer's
agreement first.

## Choosing resources for a monitor

A monitor can hold VPCs and CloudFront distributions together, or only WorkSpaces directories, or only Network Load Balancers. NLBs and WorkSpaces directories can't be combined with any other resource type (confirm current combinations in the Internet Monitor documentation). A monitor with only VPCs needs at least one VPC with an internet gateway attached.
