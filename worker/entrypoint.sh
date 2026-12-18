#!/bin/sh
# Chandra OCR worker: pick the model for this GPU, fetch it once, serve it.
#
#   (no argument)   serve; fetches what is missing first
#   fetch           only fetch (e.g. before the container loses its way out)
#   which           only say which model this GPU would get
#   anything else   is passed on to llama-server after our options
#
# CHANDRA_QUANT   auto (default) | F16 | Q8_0 | Q6_K
#                 auto: free GPU memory >= 12 GiB → F16 (the original precision),
#                 >= 7 GiB → Q8_0 (8-bit, compared in devlog 076: as good as the
#                 original on its pages); less → refuse. Q6_K only when asked: untested.
# CTX             context: image + prompt + answer (default 18000)
# API key         /run/secrets/api_key, or API_KEY_FILE, or LLAMA_API_KEY — required
# CURL_CA_BUNDLE  CA file for the fetch, where the network re-signs HTTPS (mount the
#                 host's bundle; the files are checked by sha256 all the same)
set -eu

REPO=prithivMLmods/chandra-ocr-2-GGUF
REVISION=abbe13142e5af96a4ebb65b609c510557c38d52f
MODELS=${MODELS:-/models}
LIST=/opt/chandra/models.txt
say() { echo "chandra-worker: $*" >&2; }
die() { say "$*"; exit "${2:-1}"; }

field() { awk -v n="$1" -v c="$2" '$1 == n { print $c }' "$LIST"; }

pick() {
    q=${CHANDRA_QUANT:-auto}
    if [ "$q" != auto ]; then
        [ -n "$(field "chandra-ocr-2.$q.gguf" 2)" ] || die "CHANDRA_QUANT=$q is not one of: F16 Q8_0 Q6_K auto" 64
        echo "$q"; return
    fi
    free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 0 2>/dev/null | head -1 | tr -dc 0-9)
    [ -n "$free" ] || die "no NVIDIA GPU answers (nvidia-smi). Start with --gpus / the nvidia runtime, or set CHANDRA_QUANT." 69
    name=$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader -i 0 2>/dev/null | head -1)
    if [ "$free" -ge 12288 ]; then q=F16
    elif [ "$free" -ge 7168 ]; then q=Q8_0
    else die "GPU 0 ($name) has $free MiB free; Q8_0 needs about 7 GiB. Set CHANDRA_QUANT=Q6_K to try a smaller one (untested)." 69
    fi
    say "GPU 0: $name, $free MiB free → $q"
    echo "$q"
}

fetch_one() {
    f=$1; size=$(field "$f" 2); sum=$(field "$f" 3); path=$MODELS/$f
    [ -f "$MODELS/.$f.ok" ] && [ -f "$path" ] && [ "$(cat "$MODELS/.$f.ok")" = "$sum" ] && return
    if [ ! -f "$path" ]; then
        avail=$(df -Pk "$MODELS" | awk 'NR == 2 { print $4 * 1024 }')
        have=$(stat -c %s "$path.part" 2>/dev/null || echo 0)
        [ "$avail" -gt $((size - have)) ] || die "$MODELS has too little room for $f ($size bytes)" 73
        say "fetching $f ($((size / 1048576)) MiB) from $REPO"
        curl -fsSL --retry 5 --retry-delay 10 -C - -o "$path.part" \
            "https://huggingface.co/$REPO/resolve/$REVISION/$f" || die "could not fetch $f" 75
        mv "$path.part" "$path"
    fi
    say "checking $f"
    if [ "$(sha256sum "$path" | cut -d' ' -f1)" != "$sum" ]; then
        mv "$path" "$path.bad"
        die "$f is not the expected file (kept as $f.bad)" 65
    fi
    echo "$sum" > "$MODELS/.$f.ok"
}

fetch() {
    [ -w "$MODELS" ] || die "$MODELS is not writable by uid $(id -u)" 73
    fetch_one "chandra-ocr-2.$1.gguf"
    fetch_one chandra-ocr-2.mmproj-f16.gguf
}

case "${1:-}" in
    which) pick; exit 0 ;;
    fetch) fetch "$(pick)"; exit 0 ;;
esac

if [ -f /run/secrets/api_key ]; then key=/run/secrets/api_key
elif [ -n "${API_KEY_FILE:-}" ]; then key=$API_KEY_FILE
elif [ -n "${LLAMA_API_KEY:-}" ]; then key=
else die "no API key: mount one at /run/secrets/api_key (or set API_KEY_FILE / LLAMA_API_KEY)" 64
fi
q=$(pick)
fetch "$q"
set -- --model "$MODELS/chandra-ocr-2.$q.gguf" --mmproj "$MODELS/chandra-ocr-2.mmproj-f16.gguf" \
    --alias "chandra-ocr-2-$q" --host 0.0.0.0 --port 8080 \
    --n-gpu-layers 99 --fit off --ctx-size "${CTX:-18000}" --parallel 1 --cache-ram 0 \
    --reasoning-format none --reasoning-budget 0 \
    --no-webui --no-slots --offline ${key:+--api-key-file "$key"} "$@"
say "serving chandra-ocr-2-$q"
exec /app/llama-server "$@"
