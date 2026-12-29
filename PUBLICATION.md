# Public source snapshot: servinorte-financial

Prepared from the current local application source for publication to
`edgarfede08-ui/servinorte-financial`. This is a fresh source snapshot; previous Git history
is not included. The original working application and its data were not changed.

Included: application code, dependency declarations, synthetic tests, user guides,
required assets, and bundled third-party code with its existing license notices.

Excluded: virtual environments, databases, business and experiment records,
credentials, backups, logs, generated notebooks/results, screenshots of real
records, machine-specific desktop shortcuts, and historical validation artifacts.
Private issuer identity defaults and matching test references have been replaced
with demonstration values. Historical workstation paths use `/home/usuario`.

Public visibility does not assign a new software license. Third-party components
retain their own licenses. No additional license is selected for original code.

## Configure a new installation

Run `./instalar.sh`, then `./iniciar.sh`. Configure the real issuer in the app
before using it for business. The bundled initial issuer is demonstration data.
For Google Calendar, set `SERVINORTE_GOOGLE_ACCOUNT` to your own authorized email
before launch and supply your OAuth client through the application's settings.
The placeholder `business@example.com` is not a usable Calendar account.
OAuth credentials and financial data stay local and ignored by Git.
The original README and guides describe workflows; no real records are included.

## Shell launcher permissions

After cloning a browser-uploaded copy, run `chmod +x *.sh` once before using
`./launch.sh`, `./instalar.sh`, or `./iniciar.sh`. Alternatively invoke the
launcher with `bash`. File contents are unchanged by the browser upload.
