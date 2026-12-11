#!/bin/sh
# Start from any directory. Usage: scripts/https.sh [--cert-only] [LAN_IP]
set -eu
umask 077
cd "$(dirname "$0")/.."

cert_only=false
if [ "${1:-}" = "--cert-only" ]; then
    cert_only=true
    shift
fi
if [ "$#" -gt 1 ]; then
    echo 'Использование: scripts/https.sh [--cert-only] [IPv4-адрес Mac]' >&2
    exit 2
fi
lan_ip=${1:-}
if [ -z "$lan_ip" ]; then
    default_interface=$(/sbin/route -n get default 2>/dev/null | awk '/interface:/ {print $2}')
    for interface in "$default_interface" en0 en1; do
        [ -n "$interface" ] || continue
        lan_ip=$(/usr/sbin/ipconfig getifaddr "$interface" 2>/dev/null || true)
        [ -z "$lan_ip" ] || break
    done
fi
if ! .venv/bin/python - "$lan_ip" <<'PY'
import ipaddress
import sys

try:
    address = ipaddress.IPv4Address(sys.argv[1])
except ValueError:
    sys.exit(1)
lan_ranges = ("192.168.0.0/16", "172.16.0.0/12", "10.0.0.0/8")
sys.exit(0 if any(address in ipaddress.ip_network(net) for net in lan_ranges) else 1)
PY
then
    echo 'Укажите частный IPv4 Wi-Fi на Mac, например scripts/https.sh 192.168.1.10. Сначала создайте .venv.' >&2
    exit 2
fi

tls_dir=.local-tls
ca="$tls_dir/clinic-ca.crt"
ca_key="$tls_dir/clinic-ca.key"
leaf="$tls_dir/$lan_ip"
mkdir -p "$leaf"
chmod 700 "$tls_dir" "$leaf"
if ! mkdir "$tls_dir/issue.lock" 2>/dev/null; then
    echo 'Другой процесс выпускает сертификат. Повторите запуск после завершения.' >&2
    exit 1
fi
release_lock() { rmdir "$tls_dir/issue.lock"; }
trap release_lock EXIT
trap 'exit 1' HUP INT TERM

if [ -f "$ca" ] && [ -f "$ca_key" ]; then
    if ! openssl x509 -in "$ca" -checkend 2592000 -noout >/dev/null; then
        echo 'Срок локального центра истекает. См. раздел о замене центра в docs/https.md.' >&2
        exit 1
    fi
elif [ -e "$ca" ] || [ -e "$ca_key" ]; then
    echo 'Файлы центра сохранились частично. См. раздел о замене центра в docs/https.md.' >&2
    exit 1
else
    cat > "$tls_dir/ca.cnf" <<'CNF'
[req]
distinguished_name = dn
prompt = no
x509_extensions = ca_extensions
[dn]
CN = Dental Cabinet Local CA
[ca_extensions]
basicConstraints = critical, CA:true, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
CNF
    openssl genrsa -out "$ca_key" 3072
    openssl req -new -x509 -sha256 -days 1825 -config "$tls_dir/ca.cnf" -key "$ca_key" -out "$ca"
fi

# macOS also ships LibreSSL, whose "verify" lacks OpenSSL 3's -verify_ip.
verify_leaf() {
    openssl verify -CAfile "$ca" -purpose sslserver "$1" >/dev/null 2>&1 || return 1
    openssl x509 -in "$1" -noout -text | awk -v wanted="$lan_ip" '
        /X509v3 Subject Alternative Name/ {
            getline
            count=split($0, items, ",")
            for (i=1; i<=count; i++) {
                gsub(/^[[:space:]]+|[[:space:]]+$/, "", items[i])
                if (items[i] == "IP Address:" wanted) matched=1
            }
        }
        END { exit !matched }
    ' || return 1
    cert_pub=$(openssl x509 -in "$1" -pubkey -noout) || return 1
    key_pub=$(openssl pkey -in "$2" -pubout) || return 1
    [ "$cert_pub" = "$key_pub" ]
}

if [ ! -s "$leaf/server.key" ] || [ ! -s "$leaf/server.crt" ] ||
    ! openssl x509 -in "$leaf/server.crt" -noout -checkend 86400 >/dev/null 2>&1 ||
    ! verify_leaf "$leaf/server.crt" "$leaf/server.key"; then
    cat > "$leaf/server.cnf" <<CNF
[req]
distinguished_name = dn
prompt = no
[dn]
CN = Dental Cabinet
[server_extensions]
basicConstraints = critical, CA:false
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost,IP:127.0.0.1,IP:$lan_ip
CNF
    openssl genrsa -out "$leaf/server.key.new" 2048
    openssl req -new -sha256 -key "$leaf/server.key.new" -config "$leaf/server.cnf" -out "$leaf/server.csr"
    serial=$(openssl rand -hex 16)
    openssl x509 -req -in "$leaf/server.csr" -CA "$ca" -CAkey "$ca_key" -set_serial "0x$serial" \
        -days 90 -sha256 -extfile "$leaf/server.cnf" -extensions server_extensions -out "$leaf/server.crt.new"
    verify_leaf "$leaf/server.crt.new" "$leaf/server.key.new"
    mv "$leaf/server.key.new" "$leaf/server.key"
    mv "$leaf/server.crt.new" "$leaf/server.crt"
fi
openssl x509 -in "$ca" -outform DER -out "$tls_dir/clinic-ca.cer"
echo 'Сертификат для установки доверия: .local-tls/clinic-ca.cer'
openssl x509 -in "$ca" -noout -fingerprint -sha256
echo "Адрес кабинета на обоих устройствах: https://$lan_ip:8443/"
release_lock
trap - EXIT HUP INT TERM
if [ "$cert_only" = false ]; then
    exec .venv/bin/uvicorn clinic.main:app --host "$lan_ip" --port 8443 \
        --no-proxy-headers --no-access-log --ssl-keyfile "$leaf/server.key" --ssl-certfile "$leaf/server.crt"
fi
