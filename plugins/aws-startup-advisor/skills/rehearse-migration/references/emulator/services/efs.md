---
key: efs
name: Amazon EFS
kind: storage
modes: stand_in
---

The emulator accepts file systems, mount targets and access points. In the preview, mount a local volume at the same path.

Verified by hand: v1.0.1509: a file system and a mount target were created; the mount target's address did not accept a connection on port 2049 from a container sharing the emulator's network, and the emulator opened no local listener for it. A real NFS mount was not attempted. A container of the preview therefore cannot mount it.

## Limits

- Shared access from several tasks, throughput modes and permissions are not exercised.
