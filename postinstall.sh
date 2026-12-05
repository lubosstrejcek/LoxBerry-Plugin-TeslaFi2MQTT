#!/bin/bash
# Runs as user "loxberry" after the plugin files were unpacked.
# Exit codes: 0 = ok, 1 = warning, 2 = fatal
PTEMPDIR=$1
PDIR=$3
PVERSION=$4

PCONFIG=$LBPCONFIG/$PDIR
PDATA=$LBPDATA/$PDIR
PLOGS=$LBPLOG/$PDIR

echo "<INFO> teslafi2mqtt postinstall, version $PVERSION"
mkdir -p "$PCONFIG" "$PDATA" "$PLOGS" || { echo "<ERROR> cannot create plugin folders"; exit 2; }

# Restore config saved by preupgrade.sh
if [ -d "/tmp/${PTEMPDIR}_upgrade/config" ]; then
  cp -a "/tmp/${PTEMPDIR}_upgrade/config/." "$PCONFIG/" && echo "<OK> config restored after upgrade"
  rm -rf "/tmp/${PTEMPDIR}_upgrade"
fi

CFG="$PCONFIG/teslafi2mqtt.json"
if [ ! -f "$CFG" ]; then
  cat > "$CFG" <<'EOF'
{
 "enabled": true,
 "mode": "auto",
 "token": "",
 "vehicle_id": "",
 "interval": 60,
 "topic": "teslafi",
 "home_names": "Home",
 "mqtt_host": "",
 "mqtt_port": 0,
 "mqtt_user": "",
 "mqtt_pass": "",
 "loglevel": 6
}
EOF
  echo "<OK> default config created"
fi
chmod 600 "$CFG"

# Tell the LoxBerry MQTT Gateway to relay our topics to the Miniserver
SUB="$PCONFIG/mqtt_subscriptions.cfg"
if [ ! -f "$SUB" ]; then
  echo "teslafi/#" > "$SUB"
  echo "<OK> MQTT Gateway subscription teslafi/# created"
fi

touch "$PLOGS/teslafi2mqtt.log" && chmod 664 "$PLOGS/teslafi2mqtt.log"
exit 0
