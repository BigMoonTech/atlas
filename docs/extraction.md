# Getting data off each phone

Nothing here has been run against the real phones yet. Treat each section as
the plan, and update it with what actually happened.

Register each phone once, with its own number(s), before ingesting:

```bash
factory device add <name> --platform ios|android --number +1XXXXXXXXXX
```

## iPhone

Goal: a local backup, then `Library/SMS/sms.db` out of it.

### Option A: back up from this Linux machine

```bash
sudo apt install libimobiledevice-utils usbmuxd
idevicepair pair                      # unlock the phone, tap Trust
idevicebackup2 backup --full ~/iphone-backup
```

The packaged `libimobiledevice` on Ubuntu 24.04 is old and may not talk to a
current iOS release. If pairing or backup fails, use option B rather than
fighting it.

### Option B: back up on a Mac or Windows PC

Finder (Mac) or Apple Devices / iTunes (Windows) → Back Up Now. Copy the
backup folder to this machine.

### Find sms.db in the backup

Unencrypted backup: files are stored under hashed names. The Messages
database is always:

```
<backup>/3d/3d0d7e5fb2ce288813306e4d4636395e047a3d28
```

```bash
cp <backup>/3d/3d0d7e5fb2ce288813306e4d4636395e047a3d28 ~/sms.db
factory ingest ios-smsdb ~/sms.db --device iphone
```

Encrypted backup (recommended eventually: it also carries call history): it
must be decrypted first, with the backup password. The `iphone_backup_decrypt`
Python package does this; compatibility with the current iOS release is
unverified. This step will become `factory pull ios`.

### Contacts

Simplest: iCloud.com → Contacts → select all → Export vCard, then

```bash
factory ingest vcard ~/contacts.vcf --device iphone
```

Later this comes straight from the backup's address book database.

### Check

Pick three conversations on the phone, note the oldest and newest message,
and confirm `factory search` / `factory timeline --who <name>` agree. If
"Messages in iCloud" is on and old history is missing from the backup, that is
the cause; note it here.

## Android (each phone)

### Messages

1. Install **SMS Backup & Restore** (SyncTech) from the Play Store.
2. Back up *Messages* (and *Call logs*) to **local storage only**. Include
   MMS media if attachments matter; the file gets large.
3. Move the XML to this machine (USB file transfer, or `adb pull` once
   `adb` is installed: `sudo apt install adb`).

```bash
factory ingest android-smsbr-xml ~/sms-YYYYMMDD.xml --device <name>
```

### Contacts

Contacts app → Fix & manage → Export to file (.vcf), then

```bash
factory ingest vcard ~/contacts.vcf --device <name>
```

### Check, especially for RCS

```bash
factory audit
```

Look at "One-sided months". A conversation where you know you replied but
`sent` is 0 means sent RCS messages did not make it into the export. Note
which messaging app the phone uses (Google Messages or Samsung Messages),
because it determines how much of this to expect. See the Android section of
[architecture.md](architecture.md) for what to do about it.

## Housekeeping

- Once a file is ingested it lives in the vault. Delete the loose copy in your
  home directory.
- An iPhone backup contains far more than messages. Keep it somewhere private
  or delete it after lifting what is needed.
