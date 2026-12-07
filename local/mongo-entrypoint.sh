#!/bin/sh
set -eu

printf '%s' "$MONGO_REPLICA_KEY" > /data/configdb/tourism-key
chown mongodb:mongodb /data/configdb/tourism-key
chmod 400 /data/configdb/tourism-key
exec /usr/local/bin/docker-entrypoint.sh mongod --replSet rs0 --keyFile /data/configdb/tourism-key --bind_ip_all
