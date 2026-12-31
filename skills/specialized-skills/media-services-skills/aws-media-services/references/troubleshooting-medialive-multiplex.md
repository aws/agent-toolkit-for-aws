# Troubleshooting: MediaLive Multiplex (Statmux)

Load `service-rules-medialive-multiplex.md`, `service-rules-medialive.md`,
`service-rules-mediaconnect.md` and `service-rules-encoding.md` with this file.

---

## Symptom router

```text
IF creating a multiplex, program or channel fails with a validation error:
  → See "Create and update errors" below
IF every channel went off air for a minute or two when the multiplex started:
  → See "Channels restart when the multiplex starts" below
IF one program froze or went black for tens of seconds, but every state was RUNNING:
  → See "One program drops out with no state change" below
IF one program looks blocky while others look fine:
  → See "A program is starved of bits" below
IF the uplink or partner receives nothing:
  → See "No MPTS downstream" below
IF a partner account cannot create a flow on the MPTS:
  → See "Cross-account delivery fails" below
IF charges continue after the lineup is stopped:
  → See "Charges continue after stop" below
```

---

## Create and update errors

Match the short phrase in the error message. MediaLive wording can change, so
match on the phrase, not the whole message.

| Phrase in the error | Cause | Fix |
| --- | --- | --- |
| `availability zones required` | AZ count not supported at `CreateMultiplex` (for example one AZ where single-pipeline multiplexes are not available) | Give two AZs |
| `as many multiplexes as` (HTTP 429) | `Multiplexes` quota reached (idle multiplexes count) | Delete unused multiplexes or request an increase in Service Quotas. A CloudFormation replacement also needs one spare. |
| `either constantBitrate or statmuxSettings` | Both set on one program | Keep one. For statmux, leave min and max unset or set `minimumBitrate`. |
| `exceeds transport stream bitrate` | The program minimums plus reserved bitrate exceed the TS bitrate. MediaLive uses its internal minimum when it is higher than yours. | Raise the TS bitrate, lower the reserved bitrate, or carry fewer or smaller programs. Lowering `minimumBitrate` further does not help. |
| `not compatible with multiplex` or `only supported for STANDARD channel class` | Channel class does not match the multiplex pipelines | Use `STANDARD` channels with a two-AZ multiplex |
| `can not be any other output groups` | Extra output group (for example HLS) | Use a separate channel for other outputs |
| `valid frame rates for` | Frame rate not in the accepted list (for example 30/1 or 60/1), or the wrong rate for SD lines | Use 23.98, 24, 25, 29.97, 50 or 59.94. 480-line video uses 29.97. 576-line video uses 25. |
| `Enhanced quality` or `STANDARD_QUALITY` | H.264 above 1080p, or a quality level set on a multiplex channel | Use 1080p or lower for H.264. Remove `QualityLevel`. Multiplex channels always use enhanced quality. |
| `Only input types of` | Unsupported input type (for example RTMP) | Bring the feed in over MediaConnect, RTP or SRT listener |
| `incompatible availability zone` | MediaConnect input flows not in the multiplex AZs | Put the input flows in the multiplex's AZs |
| `sourceEndBehavior` | `LOOP` on a push input | Use `CONTINUE` |
| `Cannot update a channel` | `UpdateChannel` on a running channel with a change other than the name, maintenance settings or engine version | Stop that channel only, update it, start it. Change program bitrates on the multiplex program instead, while the channel runs. |

---

## Channels restart when the multiplex starts

| | |
| --- | --- |
| **Symptom** | Channels that were `RUNNING` went `STOPPING`, then `STARTING`, then `RUNNING` again soon after `start-multiplex`. Output stopped for one to two minutes. |
| **Cause** | Starting a multiplex restarts every attached channel that is already running. |

**Decision tree:**

```text
IF the channels were started before the multiplex:
  → Start the multiplex first. Wait for RUNNING. Then start the channels.
IF the multiplex restarted while channels ran
   (for example a nightly stop and start of the multiplex only):
  → Stop the channels with the multiplex, and start them after it.
```

**Validation:** the channel state timeline after `start-multiplex` stays
`RUNNING` for channels started after the multiplex.

---

## One program drops out with no state change

| | |
| --- | --- |
| **Symptom** | One program froze or went black for tens of seconds. The channel and the multiplex stayed `RUNNING`. Other programs were fine. |
| **Check first** | Recent `update-multiplex-program` calls (CloudTrail), `PidBitrate` for that program's video PID |

**Decision tree:**

```text
IF the program's min, max, CBR value or priority changed at that time:
  → Expected. That change restarts the program's channel encoder.
  → Make such changes outside live windows.
IF the program's service descriptor changed at that time:
  → Expected. MediaLive removes the program from the MPTS and adds it again.
IF the video PID bitrate dropped to zero with no change:
  → Check list-multiplex-alerts and the channel's alerts and logs for input loss.
  → Check ActiveChannelPipeline for a pipeline switch.
```

**Monitoring:** alarm on `AWS/MediaLive` `PidBitrate` for each program's video
PID (dimensions `MultiplexId`, `ProgramName`, `Pid`, `Pipeline`), not on
channel state. Channel state does not show this outage.

---

## A program is starved of bits

| | |
| --- | --- |
| **Symptom** | A complex program (sports) looks blocky while simple programs look fine |
| **Check first** | Transport stream bitrate, reserved bitrate, each program's min, max and priority, audio bitrates |

**Decision tree:**

```text
Pool ≈ transportStreamBitrate − transportStreamReservedBitrate
       − (audio + captions + metadata of all channels)
       − TS packet and PES header overhead
IF the sum of program minimums is close to the pool:
  → Complex programs cannot get bits above their floor.
  → Lower minimumBitrate on low-complexity programs, or leave it unset.
IF transportStreamReservedBitrate is set but nothing downstream uses it:
  → Lower it. Reserved bitrate is NULL data taken from the video pool.
IF all programs have the same priority:
  → Raise priority on the program that needs quality (range -5 to 5).
IF the program reaches its maximumBitrate during complex scenes:
  → Raise its maximumBitrate if the pool allows.
IF none of these is possible:
  → Reduce program count, or raise transportStreamBitrate if the pipe allows.
```

A program cannot use QVBR or CBR rate control inside the multiplex. Multiplex
channels use `MULTIPLEX` rate control.

---

## No MPTS downstream

| | |
| --- | --- |
| **Symptom** | The uplink or partner receives nothing, or the distribution flow does not start |
| **Check first** | Multiplex state, `describe-multiplex` → `Destinations`, the flow's source entitlement ARN, flow `Messages` |

**Decision tree:**

```text
IF the flow's source entitlement ARN is not in the multiplex's Destinations:
  → The multiplex was deleted or replaced (for example a CloudFormation AZ change).
  → The flow stays STANDBY with no message until it starts. Then it fails with
    "You can't use this entitlement because it is no longer active."
  → Create new flows from the new multiplex's entitlements, in the matching AZs.
  → Delete the old flows.
IF create-flow fails with "Availability Zones ... of the entitled source must coincide":
  → Create the flow in the AZ of that multiplex pipeline.
IF the flow fails to start with "already in use as the source for another flow":
  → One entitlement feeds one flow. Use the other pipeline's entitlement,
    or re-grant one entitlement per downstream flow.
IF the multiplex is RUNNING but a program is missing:
  → Check that its channel is RUNNING. Check PidBitrate for its video PID.
IF the multiplex is IDLE:
  → Start the multiplex, then the channels.
```

---

## Cross-account delivery fails

| | |
| --- | --- |
| **Symptom** | A partner's `create-flow` on `Multiplex-<id>-pipeline-N` fails with "has not been granted to this account" |
| **Cause** | Multiplex entitlements are granted only to the owning account |

**Fix:**

1. In the owning account, create a flow on each multiplex entitlement, in that
   pipeline's AZ.
2. Grant an entitlement on each of those flows to the partner account
   (`grant-flow-entitlements`). Grant one entitlement per partner flow.
3. The partner creates flows from those entitlements. Compare AZs by AZ ID,
   because AZ names differ per account.

---

## Charges continue after stop

| | |
| --- | --- |
| **Symptom** | MediaLive charges continue after the lineup was stopped |

**Decision tree:**

```text
IF only the multiplex was stopped:
  → Its channels are still RUNNING and billing. Stop every channel too.
IF only the channels were stopped:
  → The multiplex is still RUNNING and bills the multiplexer rate. Stop it too.
IF everything is IDLE:
  → Idle multiplexes, idle channels and push inputs bill at idle rates.
    A push input bills idle whenever its channel is not running.
    Delete resources that will not run for a long time.
```
