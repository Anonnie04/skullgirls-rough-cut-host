# Optional Linux service

First extract the Linux release and copy its whole directory to
`/opt/skullgirls-rough-cut-host`. Keep `_internal` beside the executable.
Then install the included unit and environment file:

```sh
sudo cp packaging/skullgirls-rough-cut-host.service /etc/systemd/system/
sudo cp packaging/host.env.example /etc/default/skullgirls-rough-cut-host
sudo systemctl daemon-reload
sudo systemctl enable --now skullgirls-rough-cut-host
```

For Internet play, put the server's certificate chain and private key at
`/etc/rough-cut/fullchain.pem` and `/etc/rough-cut/privkey.pem` with the key
readable only by root. Use `sudo systemctl edit skullgirls-rough-cut-host`
to add this drop-in. systemd supplies the files to the dynamic service user.

```ini
[Service]
LoadCredential=cert.pem:/etc/rough-cut/fullchain.pem
LoadCredential=key.pem:/etc/rough-cut/privkey.pem
Environment=HOST_TLS_CERT=%d/cert.pem
Environment=HOST_TLS_KEY=%d/key.pem
```

Set `HOST_BIND=0.0.0.0` in `/etc/default/skullgirls-rough-cut-host`. The host
refuses public binds without TLS. Permit the selected TCP port and use the
DNS name on the certificate in the client. Apply edits and renewals with
the commands below and verify that the log reports TLS enabled.

```sh
sudo systemctl restart skullgirls-rough-cut-host
sudo systemctl status skullgirls-rough-cut-host
journalctl -u skullgirls-rough-cut-host -f
```

The service uses an automatically allocated unprivileged user and a private
temporary directory for spectator history. It does not need original game assets
or a graphical desktop. It stops cleanly on SIGTERM. To stop and disable it:

```sh
sudo systemctl disable --now skullgirls-rough-cut-host
```

These installation commands are optional; the release also runs directly from
any extracted folder using `./start-host.sh`.
