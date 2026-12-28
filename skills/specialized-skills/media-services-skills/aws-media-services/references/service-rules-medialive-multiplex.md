# Service Rules: MediaLive Multiplex

Loaded conditionally when the task involves a MediaLive Multiplex: statistical
multiplexing (statmux) in MediaLive, or MediaLive generating a multi-program
transport stream (MPTS). A MediaLive channel that only receives an MPTS as
input does not need this file. Load `service-rules-medialive.md`,
`service-rules-mediaconnect.md` and `service-rules-encoding.md` with this
file. The cross-service rules in `service-rules-core.md` are always loaded.

Service limits and the internal bitrate values in this file can change. Check
current limits in Service Quotas and the MediaLive documentation, and treat a
quoted value as an example, not a guarantee.

---

## When to use a multiplex

- A MediaLive Multiplex combines the outputs of several MediaLive channels into
  one MPTS with a fixed total bitrate. Statmux shares that bitrate among the
  programs by scene complexity.
- Use a multiplex for fixed-bandwidth distribution: satellite transponders,
  cable, terrestrial, or contribution to a partner headend that expects an MPTS.
  These workflows normally run 24/7.
- Do NOT use a multiplex for OTT or ABR delivery. Use regular MediaLive
  channels with HLS or CMAF Ingest output groups for OTT. A multiplex channel
  cannot also produce OTT outputs (see Channel rules).

## Resource model

| Resource | Role |
| --- | --- |
| Multiplex | Defines the MPTS: total bitrate, reserved bitrate, buffer delay, transport stream ID, Availability Zones. Produces one MPTS output per multiplex pipeline. |
| Multiplex program | One program in the MPTS: program number, service descriptor, CBR or statmux video settings |
| Channel | A MediaLive channel with one Multiplex output group that points at one program. One channel per program. |
| MediaConnect entitlements | The MPTS output. MediaLive creates one per multiplex pipeline. |

## Multiplex rules

- The multiplex runs one pipeline in each Availability Zone given at
  creation. A two-AZ multiplex has two pipelines. Its channels and any
  MediaConnect input flows MUST use the same AZs.
- **One AZ or two AZs.** A multiplex takes either two AZs (two pipelines) or
  one AZ (one pipeline, a single-pipeline multiplex). The single-pipeline
  multiplex is not available in every Region. When a user asks about a one-AZ
  multiplex, answer with all of these points:
  - It works only where single-pipeline multiplexes are available. Tell the
    user to check the MediaLive documentation for the Region.
  - Where they are not available, `CreateMultiplex` rejects a single AZ and
    requires two.
  - The channel class must match: `SINGLE_PIPELINE` channels need the one-AZ
    multiplex, and a two-AZ multiplex takes only `STANDARD` channels.
  - Do not say that a multiplex always needs two AZs. Do not say that a
    one-AZ multiplex is definitely available.
- The multiplex count per account and Region is limited by a Service Quotas
  quota (`Multiplexes`). The quota counts idle multiplexes too. Check the
  current value before you deploy, and request an increase if needed.
- `AvailabilityZones` cannot change in place. In CloudFormation, a change to
  `AvailabilityZones` on `AWS::MediaLive::Multiplex` replaces the multiplex.
  The replacement creates the new multiplex before it deletes the old one, so
  it needs one spare multiplex of quota. At the quota, the stack update fails
  and rolls back.
- Do not plan around a fixed maximum program count or MPTS bitrate. MediaLive
  validates the combination of program count and bitrate against its
  performance limits, and more programs leave less bitrate for each one. Check
  the current documentation for limits.

## Program rules

- `constantBitrate` and `statmuxSettings` are mutually exclusive on one
  program. MediaLive rejects a program that sets both.
- One multiplex MAY mix CBR programs and statmux programs.
- Statmux settings: `minimumBitrate`, `maximumBitrate` and `priority` (-5 to 5).
  A higher priority gets higher video quality at the expense of lower-priority
  programs.
- Leave `minimumBitrate` and `maximumBitrate` unset unless there is a specific
  reason to set them. Without them, MediaLive selects appropriate values from
  the codec, resolution and frame rate of the attached channel.

### MediaLive's own minimum and maximum bitrates

MediaLive keeps an internal minimum and maximum bitrate for each program, from
the attached channel's codec, resolution and frame rate.

- The internal minimum is the bitrate the encoder needs to encode that codec,
  resolution and frame rate successfully. A customer `minimumBitrate` below it
  is raised to it.
- The internal maximum is the point beyond which MediaLive testing found no
  quality gain for that format. A customer `maximumBitrate` above it is lowered
  to it.
- Examples (these values can change): about 1.5 Mbps minimum and
  39.5 Mbps maximum for 1920x1080 H.264 at 59.94 fps, and about 0.2 Mbps
  minimum for 720x480 H.264 at 29.97 fps.

### Decision: will the programs fit in the transport stream bitrate?

MediaLive checks that the sum of program minimums plus
`transportStreamReservedBitrate` fits in `transportStreamBitrate`. Once a
channel is attached to a program, the check uses the higher of the customer
`minimumBitrate` and MediaLive's internal minimum. A CBR program counts as the
higher of its `constantBitrate` and the internal minimum.

- A very low `minimumBitrate` does not make more programs fit.
- The check runs when you create or update a channel or program, and when you
  update the multiplex. It also blocks lowering `transportStreamBitrate` below
  the sum later.
- Fixes: raise `transportStreamBitrate`, lower `transportStreamReservedBitrate`,
  carry fewer programs, or use a lower resolution or frame rate for some
  programs.

### Reserved bitrate and buffer delay

- `transportStreamReservedBitrate` inserts extra NULL bitrate into the MPTS.
  Use it when a downstream multiplexer needs space in the MPTS to add other
  data. Reserved bitrate reduces video quality, because less bitrate is
  available to the statmux allocation.
- `maximumVideoBufferDelayMilliseconds` trades latency for quality. Lower
  values decrease latency through the system, at the expense of video quality.

### Decision: is the shared pool big enough for quality?

The pool that statmux shares among video programs is the transport stream
bitrate minus the reserved bitrate, minus each channel's audio, captions and
metadata, minus transport stream overhead (TS packet headers and PES headers,
including the PES headers on video packets). When the program minimums use
most of that pool, complex content cannot get bits above its floor.

- Lower `minimumBitrate` on low-complexity programs, such as news or cartoons,
  or leave it unset.
- Raise `priority` on the program that needs the quality.
- Reduce the program count, or raise the transport stream bitrate if the
  distribution pipe allows.
- The channel's encoder rate control (`H264Settings.RateControlMode` or
  `H265Settings.RateControlMode`) MUST be `MULTIPLEX`. The encoder cannot use
  `QVBR` or `CBR` in a multiplex channel. A CBR program is set on the
  multiplex program (`constantBitrate`), not in the encoder.

## Channel rules

- The channel class MUST match the multiplex pipelines: a two-AZ multiplex
  takes only `STANDARD` channels, and a `SINGLE_PIPELINE` channel needs a
  one-AZ multiplex. MediaLive rejects a mismatch.
- The channel MUST have only the Multiplex output group. MediaLive rejects any
  other output group. For OTT, run a separate channel from the same source.
- Video rate control mode MUST be `MULTIPLEX`. Leave the buffer size blank.
- Width, height, PAR and frame rate MUST be set explicitly. Do not follow the
  source.
- The frame-rate rule below was tested in a test account. Confirm it in the
  current MediaLive documentation before you rely on it.
- With `MULTIPLEX` rate control, the accepted frame rates for 720-line,
  1080-line and 2160-line video are 23.98, 24, 25, 29.97, 50 and 59.94.
  Integer 30 fps (30/1) and 60 fps (60/1) are rejected, with H.264 and with
  HEVC. Use 30000/1001 and 60000/1001. 480-line video MUST be 29.97, and
  576-line video MUST be 25. These are the common resolutions and frame rates
  for linear television. The rule comes from `MULTIPLEX` rate control, so it
  does not apply to progressive HEVC in a regular channel. Interlaced HEVC is
  checked the same way, even outside a multiplex.
- Multiplex channels always use enhanced quality settings. H.264 cannot use
  enhanced quality above 1080p, so an H.264 multiplex output cannot go above
  1080p.
- The docs limit multiplex output video to 1080p. MediaLive accepts a 2160p
  HEVC output on a multiplex channel at creation, so an accepted
  `CreateChannel` does NOT prove that UHD works in a multiplex. Do not plan
  UHD statmux without testing it in the target account. This limit is about
  the output. The input resolution is separate.
- A multiplex channel cannot pause its output through the channel schedule.
- Channel encoder settings change only when the channel is IDLE. On a RUNNING
  channel, `UpdateChannel` accepts only the name, the maintenance settings and
  the channel engine version. Stop only that channel to change other settings.
  The multiplex and the other programs keep running. Program bitrates are not
  channel settings: change them on the multiplex program while the channel
  runs.

## Input rules

- Input types for a channel with a Multiplex output: use `MEDIACONNECT`,
  `RTP_PUSH` or `SRT_LISTENER` for live sources, and `MP4_FILE` or `TS_FILE`
  for files. MediaLive rejects other types, such as `RTMP_PUSH`.
- Do NOT recommend `SRT_CALLER`. MediaLive accepts it, but it works with a
  multiplex channel only when a VPC input is also attached to the channel
  (and not used).
- A `MEDIACONNECT` input's flows MUST be in the multiplex's AZs. MediaLive
  rejects a channel whose input flows are in other AZs.
- Push inputs (RTP, SRT) MUST use `SourceEndBehavior: CONTINUE`. `LOOP` is
  allowed only for file inputs.

## MPTS delivery (MediaConnect)

- A multiplex has no configurable output destination. MediaLive sends each
  MPTS pipeline to MediaConnect in the owning account.
- `CreateMultiplex` creates one MediaConnect entitlement per multiplex
  pipeline, named `Multiplex-<multiplexId>-pipeline-<n>`. They are granted only
  to the owning account and are unencrypted. Read their ARNs from
  `describe-multiplex` → `Destinations[].MediaConnectSettings.EntitlementArn`.
- Build one MediaConnect flow per multiplex pipeline, sourced from that
  pipeline's entitlement and placed in that pipeline's AZ (MediaConnect
  rejects other AZs). Add the distribution outputs on those flows.
  MediaConnect rules for flows on entitlements (AZ placement, one flow per
  entitlement, re-granting to another account) are in
  `service-rules-mediaconnect.md`.
- Another account cannot use the multiplex entitlements directly. Build the
  flow in the owning account, then grant an entitlement on that flow to the
  other account.
- MediaLive cannot encrypt the MPTS on its way to MediaConnect. Encrypt it on
  the distribution side: use the encryption options of the flow outputs, and
  encrypt any entitlements you grant from those flows.
- The entitlement ARNs do not change when the multiplex stops and starts.

## Security considerations

- The MPTS reaches MediaConnect unencrypted, and MediaLive has no setting to
  change that. Encrypt on the distribution side: use encryption on the flow
  outputs, and encrypt every entitlement you grant from those flows.
- Grant entitlements only to the accounts that must receive the MPTS, and
  revoke them when a partner no longer needs the feed. Use one entitlement
  per partner flow so access can be revoked per partner.
- Scope the MediaLive role and the flow output CIDRs or VPC interfaces to the
  specific sources and destinations. Do not open flow outputs to `0.0.0.0/0`.
- Monitor the delivery path: alarm on `PidBitrate` for each program, watch
  multiplex alerts, and enable CloudTrail to record changes to multiplexes,
  programs, channels, flows and entitlements.

## Lifecycle rules

- Create in this order: MediaConnect input flows (if any, in the multiplex
  AZs), multiplex, programs, inputs, channels (each channel references its
  program).
- Start the multiplex first. Wait for `RUNNING`. Then start the channels.
  Starting a multiplex restarts every attached channel that is already
  running. In testing, each channel went `STOPPING` → `STARTING` →
  `RUNNING`, about 105 seconds without output.
- A channel can start while its multiplex is IDLE. That start is wasted: the
  channel bills while its output goes to a stopped multiplex, and the
  multiplex start restarts the channel anyway.
- Stopping a channel leaves the multiplex RUNNING. Stopping the multiplex does
  NOT stop its channels. They keep running and billing.
- Changing `minimumBitrate`, `maximumBitrate`, `constantBitrate` or `priority`
  on a running program is accepted while the channel runs, but it restarts
  that program's channel encoder. In testing, a `maximumBitrate` change stopped
  that program's video for about 40 seconds. Other programs were not affected.
  The channel state stayed `RUNNING`, so state polling does not show the
  outage. Make these changes outside live windows.
- Changing a program's service descriptor removes the program from the MPTS
  and adds it again, without an encoder restart.
- Changing `preferredChannelPipeline` causes a discontinuity in the program
  when the currently selected channel pipeline differs from the preferred
  pipeline and the preferred pipeline is as healthy as the current one.
- On a running multiplex, `UpdateMultiplex` can change the transport stream
  bitrate, reserved bitrate and transport stream ID without an interruption.
  The bitrate sum check still applies. `maximumVideoBufferDelayMilliseconds`
  can change only while the multiplex is IDLE.
- A program and its channel can be added while the multiplex is running.
  MediaLive adds the program to the PAT, PMT and SDT, and the other programs
  continue. Existing statmux programs may get fewer bits, because the new
  program shares the pool.
- Deleting a multiplex deletes its entitlements, even when a flow uses one.
  MediaLive does not block the delete. The flow is left orphaned in `STANDBY`
  with no error message, and it fails only when it starts.
- A replaced multiplex (new ID) has new entitlements. Recreate the flows from
  the new entitlements. `AWS::MediaLive::Multiplex` returns only `Arn`, `Id`,
  `PipelinesRunningCount`, `ProgramCount` and `State` through `Fn::GetAtt`, so
  a template cannot pass the entitlement ARNs to a flow. A replacement needs
  a manual flow update or a custom resource.

## Monitoring

- CloudWatch namespace `AWS/MediaLive`:
  - `PidBitrate`, dimensions `MultiplexId`, `ProgramName`, `Pid`, `Pipeline`,
    at 10-second resolution. A program's video PID dropping to zero shows a
    program outage that channel state does not show.
  - `ActiveChannelPipeline`, dimensions `MultiplexId`, `ProgramName`,
    `Pipeline`.
- `list-multiplex-alerts` returns multiplex alerts, such as lost communication
  with a channel encoder and stopped UDP input while a channel restarts.
- The MPTS carries PAT, NIT, SDT, TDT and null PIDs, and a PMT, video and
  audio PID for each program.

## Cost

- Statmux cost is the inputs, plus one statmux output per program channel, plus
  add-ons, plus the multiplexer.
- The statmux output price depends on codec and resolution tier. There is no
  bitrate dimension and no separate price for CBR programs. Lowering a
  program's bitrate does not lower its price. The tiers:

  | Video | Tier |
  | --- | --- |
  | 576 lines or fewer, 30 fps or less | SD |
  | 576 lines or fewer, above 30 fps | HD |
  | 720 lines, any frame rate | HD |
  | 1080 lines, 30 fps or less | HD |
  | 1080 lines, above 30 fps | FHD |
  | Above 1920x1080 | UHD |

  The tier boundaries can change. Confirm them on the MediaLive pricing page.

- HEVC statmux outputs cost more than AVC at the same tier. Compare the current
  rates before you choose a codec.
- The multiplexer has one running rate, which does not depend on program count
  or MPTS bitrate. An idle multiplex bills at an idle rate. An idle channel
  bills at the idle-channel rate, not the statmux output rate.
- Multiplex workflows usually run 24/7, so compare reserved pricing for the
  multiplexer and the statmux outputs with on-demand.
- Get current rates from the MediaLive pricing page or the Price List API.
  Statmux usage types have the form `EML2-<region code>-MUX-*`, for example
  `EML2-USE1-MUX-AVC-SD`, `EML2-USE1-MUX-ACTIVE` and `EML2-USE1-MUX-IDLE`.
- To stop running charges, stop every channel AND the multiplex.
