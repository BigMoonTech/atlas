"""Source parsers. Each turns one raw export into a stream of observations
(MessageObs, ContactObs, CallObs, VoicemailObs, FileObs, PhotoObs, LocationObs).

To add a source: write `parse(path, device, region, scratch)` yielding
observations and register it here. Nothing downstream needs to change.
Folder-shaped sources also register an `entries(src)` function in
TREE_SOURCES that lists (file, logical path) pairs to place in the vault.
"""

from . import android_smsbr, folder, google_timeline, ios_backup, ios_smsdb, vcard

PARSERS = {
    "android-smsbr-xml": android_smsbr.parse,
    "android-smsbr-calls": android_smsbr.parse_calls,
    "android-visualvoicemail": folder.parse_visualvoicemail,
    "folder": folder.parse,
    "google-timeline": google_timeline.parse,
    "ios-backup": ios_backup.parse,
    "ios-smsdb": ios_smsdb.parse,
    "vcard": vcard.parse,
}

TREE_SOURCES = {
    "android-visualvoicemail": folder.entries,
    "folder": folder.entries,
    "ios-backup": ios_backup.entries,
}
