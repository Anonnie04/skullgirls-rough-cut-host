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

Edit `/etc/default/skullgirls-rough-cut-host` to set `HOST_BIND=0.0.0.0` for LAN
access, change the port, or change the room limit. Apply edits with:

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
