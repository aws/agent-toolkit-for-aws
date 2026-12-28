# Workflow: MediaLive Multiplex to MediaConnect

Use this workflow to build, change, or operate a MediaLive multiplex that
produces an MPTS for fixed-bandwidth distribution. Load
`service-rules-medialive-multiplex.md`, `service-rules-medialive.md`,
`service-rules-mediaconnect.md` and `service-rules-encoding.md` with it.

---

## Discovery questions

Ask these in order before you create resources.

1. What is the total bitrate of the distribution pipe (transponder, cable
   slot, partner link)? This sets `transportStreamBitrate`.
2. How many programs? More programs leave less bitrate for each one, and
   MediaLive validates the combination against its limits. More pipes need
   more multiplexes, and the `Multiplexes` Service Quotas quota limits the
   count per Region.
3. For each program: codec (H.264 or HEVC), resolution, frame rate, and
   whether it is CBR or statmux. The frame rate MUST be in the accepted list
   (23.98, 24, 25, 29.97, 50, 59.94). Plan 1080p or lower: the docs limit
   multiplex output video to 1080p. MediaLive accepts a 2160p HEVC output at
   channel creation, but that does not prove UHD works. Do not plan UHD statmux
   without testing it in the target account. These frame-rate and resolution
   values can change: confirm them in the current MediaLive documentation, as
   `service-rules-medialive-multiplex.md` says.
4. Which programs need priority (sports) and which are low complexity (news,
   cartoons)?
5. What are the sources and their transport? For live sources use
   MediaConnect, RTP push or SRT listener. MP4 and TS files also work. RTMP is
   not supported. Do not use SRT caller. MediaConnect input flows must be in
   the multiplex AZs.
6. Where does the MPTS go: an uplink in your account, or a partner account?
   What protocol does the far end need (RTP, RTP-FEC, RIST, Zixi, SRT)?
7. Does a downstream multiplexer need space in the MPTS for its own data?
   That sets `transportStreamReservedBitrate`. Otherwise leave it at 0.
8. How much latency can the distribution tolerate? Lower
   `maximumVideoBufferDelayMilliseconds` cuts latency but lowers quality.

Multiplex workflows normally run 24/7, so include reserved pricing in the cost
estimate.

## Plan validation

Check the plan against these points before you present it.

- The multiplex AZs match the AZs of any MediaConnect input flows.
- The multiplex count fits the quota, with one spare if CloudFormation may
  replace a multiplex.
- Every program channel uses a channel class that matches the multiplex
  pipelines (STANDARD for a two-AZ multiplex), has only the Multiplex output
  group, uses
  `MULTIPLEX` rate control, and has explicit width, height, PAR and frame rate.
- No program sets both `constantBitrate` and `statmuxSettings`.
- Statmux programs leave `minimumBitrate` and `maximumBitrate` unset unless
  there is a specific reason.
- The program minimums fit in the transport stream bitrate after reserved
  bitrate. Remember that MediaLive applies its own per-program minimum from
  the codec, resolution and frame rate.
- One distribution flow per multiplex pipeline, each in that pipeline's AZ.
- For a partner account: one re-granted entitlement per partner flow.
- The security points in `service-rules-medialive-multiplex.md` (Security
  considerations): encryption on flow outputs and granted entitlements,
  entitlements only to the accounts that need them, scoped CIDRs, monitoring.

## Creation order

| Step | Action | Notes |
| --- | --- | --- |
| 1 | IAM role for MediaLive | Same trust policy as any MediaLive channel |
| 2 | MediaConnect input flows (if you use MEDIACONNECT inputs) | In the AZs you will give the multiplex |
| 3 | `create-multiplex` | Poll until `IDLE`. |
| 4 | `create-multiplex-program` for each program | CBR or statmux video settings |
| 5 | `create-input` for each channel | One input per channel |
| 6 | `create-channel` for each program | Destination `MultiplexSettings` with `MultiplexId` and `ProgramName` |
| 7 | Read the entitlement ARNs | `describe-multiplex` → `Destinations[].MediaConnectSettings.EntitlementArn` |
| 8 | `create-flow` for each pipeline | Source is the entitlement. AZ is that pipeline's AZ. |
| 9 | Add flow outputs, or grant entitlements to a partner | One entitlement per partner flow |

## Startup order

| Step | Action | Ready state |
| --- | --- | --- |
| 1 | Start the MediaConnect input flows (if any) and the sources | Flow `ACTIVE` |
| 2 | `start-multiplex` | `RUNNING` |
| 3 | `start-channel` for each program | `RUNNING` |
| 4 | Start the distribution flows | Flow `ACTIVE` |
| 5 | Check `PidBitrate` for every program's video PID | Non-zero |

Start the multiplex before the channels. Starting a multiplex restarts any
channel that is already running, which costs about one to two minutes of
output per channel. Leave enough lead time before air.

## Shutdown order

| Step | Action | Stopped state |
| --- | --- | --- |
| 1 | `stop-channel` for each program | `IDLE` |
| 2 | `stop-multiplex` | `IDLE` |
| 3 | Stop the distribution and input flows | Flow `STANDBY` |

Stopping only the multiplex does not stop the channels. They keep billing.

## Changes on a running multiplex

| Change | Procedure | Effect on air |
| --- | --- | --- |
| A channel's encoder settings (not bitrates) | Stop that channel, update it, start it | That program is off air while stopped. Others continue. |
| A program's min, max, CBR value or priority | `update-multiplex-program` while the channel runs | That program's encoder restarts and its video stops for tens of seconds. Others continue. |
| A program's service descriptor | `update-multiplex-program` | That program is removed from the MPTS and added again. No encoder restart. |
| A program's `preferredChannelPipeline` | `update-multiplex-program` | A discontinuity in that program if it switches to an equally healthy pipeline |
| Add a program | Create the program and its channel, then start the channel | The other programs continue. Statmux programs share the pool with the new program. |
| Transport stream bitrate, reserved bitrate or transport stream ID | `update-multiplex` | No interruption. The sum check applies, so you cannot go below the program minimums. |
| Buffer delay (`maximumVideoBufferDelayMilliseconds`) | Not possible while running. Stop the channels and the multiplex first. | Every program is off air while stopped. |
| Availability Zones | Not possible in place. Create a new multiplex. | New multiplex ID and new entitlements. Rebuild the flows. |

Make program and bitrate changes outside live windows. Watch `PidBitrate`
during any change, because the channel state stays `RUNNING` during a program
restart.

## Replacing or deleting a multiplex

1. Check quota. A replacement needs one spare multiplex.
2. Create the new multiplex, programs and channels.
3. Read the new entitlement ARNs.
4. Create new distribution flows from the new entitlements, in the new
   pipeline AZs. Move the outputs, or re-grant partner entitlements.
5. Stop and delete the old channels and the old multiplex.
6. Delete the old flows. They stay in `STANDBY` with no error after the old
   multiplex is deleted, so they are easy to miss.

In CloudFormation, a change to `AvailabilityZones` replaces the multiplex. The
template cannot pass the new entitlement ARNs to a flow, so do steps 3-4 by
hand or with a custom resource.
