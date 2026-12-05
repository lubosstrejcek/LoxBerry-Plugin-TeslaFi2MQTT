#!/bin/bash
# Runs as root after the complete installation: creates and (re)starts the systemd service.
PDIR=$3
PBIN=$LBPBIN/$PDIR
PLOGS=$LBPLOG/$PDIR
SERVICE=/etc/systemd/system/teslafi2mqtt.service

echo "<INFO> teslafi2mqtt postroot: installing systemd service"
chmod 755 "$PBIN/teslafi2mqtt.py"
mkdir -p "$PLOGS" && chown loxberry:loxberry "$PLOGS"
touch "$PLOGS/teslafi2mqtt.log" && chown loxberry:loxberry "$PLOGS/teslafi2mqtt.log"

cat > "$SERVICE" <<EOT
[Unit]
Description=TeslaFi to MQTT (LoxBerry plugin teslafi2mqtt)
After=network-online.target mosquitto.service
Wants=network-online.target

[Service]
Type=simple
User=loxberry
Group=loxberry
Environment=PYTHONUNBUFFERED=1
Environment=LBHOMEDIR=$LBHOMEDIR
ExecStart=/usr/bin/python3 $PBIN/teslafi2mqtt.py
StandardOutput=append:$PLOGS/teslafi2mqtt.log
StandardError=append:$PLOGS/teslafi2mqtt.log
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
EOT
chmod 644 "$SERVICE"
systemctl daemon-reload || { echo "<ERROR> systemctl daemon-reload failed"; exit 2; }
systemctl enable teslafi2mqtt.service || echo "<WARNING> could not enable service"
systemctl restart teslafi2mqtt.service || echo "<WARNING> could not start service"

# Make the MQTT Gateway pick up the new subscription file
if [ -x "$LBHOMEDIR/sbin/mqtt-handler.pl" ]; then
  "$LBHOMEDIR/sbin/mqtt-handler.pl" action=restartgateway >/dev/null 2>&1 || true
fi
echo "<OK> teslafi2mqtt service installed"
exit 0
