#!/usr/bin/env bash
# Run as root on a dedicated Ubuntu 24.04 Azure VM with a persistent OS disk.
# Azure VM Run Command can invoke its script through /bin/sh.
if [ -z "${BASH_VERSION:-}" ]; then
    exec /bin/bash "$0" "$@"
fi
set -Eeuo pipefail
umask 022
export DEBIAN_FRONTEND=noninteractive
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
export LC_ALL=C

fqdn=${1:-}
label='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
if [[ $# != 1 || ${#fqdn} -gt 253 || ! $fqdn =~ ^($label\.){2,}cloudapp\.azure\.com$ ]]; then
    echo 'Usage: bootstrap.sh <public-IP DNS name ending in .cloudapp.azure.com>' >&2
    exit 2
fi
if [[ $(id -u) != 0 ]]; then
    echo 'Run the bootstrap as root on the Azure VM.' >&2
    exit 2
fi
# shellcheck source=/dev/null
. /etc/os-release
if [[ $ID != ubuntu || $VERSION_ID != 24.04 ]]; then
    echo 'This bootstrap targets Ubuntu 24.04 LTS.' >&2
    exit 2
fi
case "$(uname -m)" in
    x86_64)
        arch=amd64
        uv_arch=x86_64
        uv_sum=04f8b82f5d47f0512dcd32c67a4a6f16a0ea27c81537c338fd0ad6b23cebe829
        ollama_sum=0fd1dece38a1c6242e8013ce20b597345c5de072ae6b320160edb0e729ef1de1
        caddy_sum=5b8cb7faf8726a2028ad96a66e54e6e81e8f361bc6175e5d22bbd997cc5177fb
        ;;
    aarch64)
        arch=arm64
        uv_arch=aarch64
        uv_sum=94500fb064ae3c971a873cba64d94694c50677e0a4dbf78735c80509e7429919
        ollama_sum=ce2ebf080a5fee73ffd51bdf4684ccb5d44b3ee5bd4ac6fa80155595b26bb910
        caddy_sum=5e377cff994fc9362a6fcf695c53f226cfca3a3ef85bd3a3687cf252d6310165
        ;;
    *) echo 'The release provides x86_64 and aarch64 Linux binaries.' >&2; exit 2 ;;
esac

root=/opt/talent-scout-azure
revision=8ba3076d04146cefe5e2cd1c42d37a8d14cef402
app=$root/$revision
tools=$root/tools-uv0.11.29-ollama0.32.13-caddy2.11.9
model_sum=359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7
install -d -m 0755 "$root"
exec 9>"$root/install.lock"
flock -n 9 || { echo 'Another bootstrap is running.' >&2; exit 1; }
work=$(mktemp -d "$root/.install.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
if [[ -e $root/origin && $(cat "$root/origin") != "$fqdn" ]]; then
    echo 'This VM already serves a different Talent Scout hostname.' >&2
    exit 1
fi

apt-get -qq update
apt-get -qq install -y --no-install-recommends ca-certificates curl git jq python3.12 zstd
fetch() {
    local url=$1 digest=$2 file=$3
    curl --fail --location --silent --show-error --retry 4 --proto '=https' --proto-redir '=https' \
        --output "$file" "$url"
    printf '%s  %s\n' "$digest" "$file" | sha256sum --check --status
}

if [[ ! -d $tools ]]; then
    mkdir -p "$work/tools/bin"
    uv_bundle="uv-$uv_arch-unknown-linux-gnu"
    fetch "https://github.com/astral-sh/uv/releases/download/0.11.29/$uv_bundle.tar.gz" "$uv_sum" "$work/uv.tgz"
    tar -xzf "$work/uv.tgz" --strip-components=1 -C "$work/tools/bin" "$uv_bundle/uv"
    fetch "https://github.com/ollama/ollama/releases/download/v0.32.13/ollama-linux-$arch.tar.zst" "$ollama_sum" "$work/ollama.tar.zst"
    tar --zstd -xf "$work/ollama.tar.zst" -C "$work/tools"
    rm "$work/ollama.tar.zst"
    fetch "https://github.com/caddyserver/caddy/releases/download/v2.11.9/caddy_2.11.9_linux_$arch.tar.gz" "$caddy_sum" "$work/caddy.tgz"
    tar -xzf "$work/caddy.tgz" -C "$work/tools/bin" caddy
    test -x "$work/tools/bin/ollama"
    test -x "$work/tools/bin/uv"
    test -x "$work/tools/bin/caddy"
    mv "$work/tools" "$tools"
fi
if [[ ! -d $app ]]; then
    git init -q "$work/source"
    git -C "$work/source" fetch -q --depth=1 https://github.com/tsj2003/talent-market-scout.git "$revision"
    git -C "$work/source" checkout --quiet --detach FETCH_HEAD
    test "$(git -C "$work/source" rev-parse HEAD)" = "$revision"
    mv "$work/source" "$app"
fi
install -d -m 0755 "$root/public/demo"
if ! cmp -s "$app/demo/talent-scout-walkthrough.mp4" "$root/public/demo/graph-walkthrough.mp4"; then
    install -m 0644 "$app/demo/talent-scout-walkthrough.mp4" "$work/graph-walkthrough.mp4"
    mv -f "$work/graph-walkthrough.mp4" "$root/public/demo/graph-walkthrough.mp4"
fi
media_revision=1d8fdd16978142fd68a780dc81ce620b5a96b7da
video_sum=b0c5f4e88a93949b78abc5e28822441a12333528f5dd5a425beb6dc12d880ec9
video="$root/public/demo/agent-run.mp4"
if [[ ! -f $video ]] || ! printf '%s  %s\n' "$video_sum" "$video" | sha256sum --check --status; then
    fetch "https://raw.githubusercontent.com/tsj2003/talent-market-scout/$media_revision/demo/azure-agent-run.mp4" "$video_sum" "$work/agent-run.mp4"
    chmod 0644 "$work/agent-run.mp4"
    mv -f "$work/agent-run.mp4" "$video"
fi
(
    cd "$app"
    test "$(git rev-parse HEAD)" = "$revision"
    export UV_CACHE_DIR="$work/uv-cache"
    "$tools/bin/uv" export --locked --no-dev --no-emit-project --format requirements-txt -o "$work/requirements.txt" --quiet
    if [[ ! -x .venv/bin/python ]]; then
        "$tools/bin/uv" venv --python /usr/bin/python3.12 .venv
    fi
    "$tools/bin/uv" pip sync --python .venv/bin/python --require-hashes --only-binary :all: "$work/requirements.txt"
    PYTHONPATH=src .venv/bin/python -c 'from talent_scout.graph import build_graph'
)

# Stage the registry manifest and each content-addressed model layer before starting inference.
models=$root/models
registry=https://registry.ollama.ai/v2/library/qwen3
install -d -m 0755 "$models/blobs" "$models/manifests/registry.ollama.ai/library/qwen3"
manifest="$models/manifests/registry.ollama.ai/library/qwen3/4b"
if [[ ! -f $manifest ]] || ! printf '%s  %s\n' "$model_sum" "$manifest" | sha256sum --check --status; then
    fetch "$registry/manifests/4b" "$model_sum" "$work/manifest"
else
    cp "$manifest" "$work/manifest"
fi
jq -er '.config.digest, .layers[].digest' "$work/manifest" > "$work/digests"
while IFS= read -r digest; do
    [[ $digest =~ ^sha256:[a-f0-9]{64}$ ]]
    hash=${digest#sha256:}
    blob="$models/blobs/sha256-$hash"
    if [[ -f $blob ]] && printf '%s  %s\n' "$hash" "$blob" | sha256sum --check --status; then
        continue
    fi
    fetch "$registry/blobs/$digest" "$hash" "$work/blob"
    chmod 0644 "$work/blob"
    mv -f "$work/blob" "$blob"
done < "$work/digests"
install -m 0644 "$work/manifest" "$manifest"

cat > "$work/talent-scout-model.service" <<UNIT
[Unit]
Description=Talent Scout local Qwen inference
After=network.target
[Service]
DynamicUser=yes
StateDirectory=talent-scout-model
Environment=HOME=/var/lib/talent-scout-model
Environment=OLLAMA_HOST=127.0.0.1:11434
Environment=OLLAMA_MODELS=$models
Environment=OLLAMA_NOPRUNE=1
Environment=OLLAMA_NO_CLOUD=1
IPAddressDeny=any
IPAddressAllow=localhost
ExecStart=$tools/bin/ollama serve
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
UNIT
cat > "$work/talent-scout.service" <<UNIT
[Unit]
Description=Talent Scout web application
After=network-online.target talent-scout-model.service
Wants=network-online.target talent-scout-model.service
[Service]
DynamicUser=yes
StateDirectory=talent-scout
StateDirectoryMode=0700
WorkingDirectory=$app
Environment=PYTHONPATH=$app/src
Environment=PYTHONDONTWRITEBYTECODE=1
Environment=SCOUT_DATA_DIR=/var/lib/talent-scout
Environment=SCOUT_PUBLIC_ORIGIN=https://$fqdn
Environment=SCOUT_MODEL_TIMEOUT=180
Environment=SCOUT_TARGET=12
ExecStart=$app/.venv/bin/python -m talent_scout serve --live --port 8765
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
UNIT
cat > "$work/Caddyfile" <<CONFIG
{
	admin off
}
$fqdn {
	@recordings path /demo/graph-walkthrough.mp4 /demo/agent-run.mp4
	handle @recordings {
		root * $root/public
		file_server
	}
	handle {
		reverse_proxy 127.0.0.1:8765
	}
}
CONFIG
"$tools/bin/caddy" validate --adapter caddyfile --config "$work/Caddyfile"
restart_https=false
if systemctl is-active --quiet talent-scout-https.service && ! cmp -s "$work/Caddyfile" "$root/Caddyfile"; then
    restart_https=true
fi
install -m 0644 "$work/Caddyfile" "$root/Caddyfile"
cat > "$work/talent-scout-https.service" <<UNIT
[Unit]
Description=HTTPS for Talent Scout
After=network-online.target talent-scout.service
Wants=network-online.target
[Service]
DynamicUser=yes
StateDirectory=talent-scout-https
Environment=XDG_DATA_HOME=/var/lib/talent-scout-https
Environment=XDG_CONFIG_HOME=/var/lib/talent-scout-https
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
ExecStart=$tools/bin/caddy run --adapter caddyfile --config $root/Caddyfile
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
UNIT

for service in talent-scout-model talent-scout talent-scout-https; do
    install -m 0644 "$work/$service.service" /etc/systemd/system/
done
systemctl daemon-reload
systemctl enable --now talent-scout-model.service
curl -fsS --retry 12 --retry-delay 2 --retry-connrefused http://127.0.0.1:11434/api/tags \
    | jq --exit-status --arg expected "$model_sum" 'any(.models[]; .name == "qwen3:4b" and .digest == $expected)' > /dev/null
systemctl enable --now talent-scout.service
curl -fsS --retry 12 --retry-delay 2 --retry-connrefused http://127.0.0.1:8765/api/preferences > /dev/null
systemctl enable --now talent-scout-https.service
if [[ $restart_https == true ]]; then
    systemctl restart talent-scout-https.service
fi
printf '%s\n' "$fqdn" > "$root/origin"
# Succeed only once the upstream and a publicly trusted certificate are both ready.
for ((attempt=0; attempt<45; attempt++)); do
    if curl -fsS --max-time 5 --resolve "$fqdn:443:127.0.0.1" "https://$fqdn/api/preferences" 2>/dev/null \
        | jq -e 'has("currency")' > /dev/null; then
        printf 'Talent Scout is ready at https://%s/\n' "$fqdn"
        exit 0
    fi
    sleep 3
done
echo 'TLS verification did not complete. Check the Azure DNS label, inbound TCP 80/443 and journalctl -u talent-scout-https.' >&2
exit 1
