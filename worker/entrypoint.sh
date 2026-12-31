#!/bin/sh
# Chandra OCR worker: pick the model for this GPU, fetch it once, serve it, and give the
# GPU up to other work when asked or when another program starts using it (devlog 078).
#
#   (no argument)   serve; fetches what is missing first
#   fetch           only fetch (e.g. before the container loses its way out)
#   which           only say which model this GPU would get
#   anything else   is passed on to llama-server after our options
#
# CHANDRA_QUANT   auto (default) | F16 | Q8_0 | Q6_K
#                 auto: free GPU memory >= 12 GiB → F16 (the original precision),
#                 >= 7 GiB → Q8_0 (8-bit, compared in devlog 076: as good as the
#                 original on its pages); less → wait until there is. Q6_K only when asked: untested.
# CTX             context per page: image + prompt + answer (default 18000)
# PARALLEL        pages read at once (default 1). Each more needs about 620 MiB (measured with
#                 CTX 18000, 12-31); the wrapper's "slots" for this worker must say the same (0.2.3)
# API key         /run/secrets/api_key, or API_KEY_FILE, or LLAMA_API_KEY — required
# CURL_CA_BUNDLE  CA file for the fetch, where the network re-signs HTTPS (mount the
#                 host's bundle; the files are checked by sha256 all the same)
#
# Giving way (0.2.0). The model server runs only while all of these hold; otherwise it is
# stopped and the GPU memory is free. The wrapper sees /health fail and reads the page it was
# sending here somewhere else.
# YIELD_FILE      if this file exists, stop at once (default /run/chandra/yield; mount a host
#                 directory there, not the file itself). Another job creates it before it needs
#                 the GPU and removes it when done.
# OTHERS_MIB      stop when the GPU's used memory grows this much above what it was with our
#                 model loaded: someone else started (default 1024). Inside a container
#                 nvidia-smi lists no processes, so memory is all there is to go by.
# POWER_MAX_W     do not serve while the GPU's power limit is above this (empty: no check).
#                 The container cannot set the limit; set it on the host (nvidia-smi -pl).
# UP_AFTER_S      after stopping, or not being able to start, start only when the GPU has been free this long
#                 (default 300): no yield file, enough free memory, power limit ok.
# CHECK_S         how often to look (default 2)
# NVSMI_FAIL_EXIT_S  when nvidia-smi keeps failing this long, exit so that Docker's restart policy
#                 starts the container again (default 60; 0: never). On cgroup v2 + the systemd
#                 driver a container can lose its GPU device access when systemd re-applies device
#                 rules ("Failed to initialize NVML: Unknown Error"); a restart gives it back (0.2.2).
set -eu

REPO=prithivMLmods/chandra-ocr-2-GGUF
REVISION=abbe13142e5af96a4ebb65b609c510557c38d52f
MODELS=${MODELS:-/models}
LIST=/opt/chandra/models.txt
YIELD_FILE=${YIELD_FILE:-/run/chandra/yield}
OTHERS_MIB=${OTHERS_MIB:-1024}
POWER_MAX_W=${POWER_MAX_W:-}
UP_AFTER_S=${UP_AFTER_S:-300}
CHECK_S=${CHECK_S:-2}
NVSMI_FAIL_EXIT_S=${NVSMI_FAIL_EXIT_S:-60}
PARALLEL=${PARALLEL:-1}
case $PARALLEL in ''|*[!0-9]*|0) echo "chandra-worker: PARALLEL=$PARALLEL is not a whole number >= 1" >&2; exit 64 ;; esac
say() { echo "chandra-worker: $*" >&2; }
die() { say "$1"; exit "${2:-1}"; }

field() { awk -v n="$1" -v c="$2" '$1 == n { print $c }' "$LIST"; }

# free and used MiB, the power limit in whole watts, the name: "free used power name".
# When nvidia-smi fails it prints its first line of output instead and returns 1: before 0.2.2
# an NVML error turned into "0 MiB free" and looked like a full GPU.
gpu() {
    out=$(nvidia-smi --query-gpu=memory.free,memory.used,power.limit,name,memory.total \
        --format=csv,noheader,nounits -i 0 2>&1) && rc=0 || rc=$?
    line=$(printf '%s\n' "$out" | head -1)
    case $line in
        [0-9]*) [ "$rc" = 0 ] && { printf '%s\n' "$line" |
                    awk -F', *' '{ printf "%d %d %d %s, %d MiB\n", $1, $2, $3, $4, $5 }'; return 0; } ;;
    esac
    echo "nvidia-smi failed (exit $rc): ${line:-no output}"
    return 1
}

need_mib() {   # free memory a model needs to start (+640 for each page slot past the first)
    case $1 in F16) b=12288 ;; Q8_0) b=7168 ;; *) b=6144 ;; esac
    echo $((b + 640 * (PARALLEL - 1)))
}

pick() {   # $1: free MiB (auto only)
    q=${CHANDRA_QUANT:-auto}
    if [ "$q" != auto ]; then
        [ -n "$(field "chandra-ocr-2.$q.gguf" 2)" ] || die "CHANDRA_QUANT=$q is not one of: F16 Q8_0 Q6_K auto" 64
        echo "$q"; return
    fi
    if [ "$1" -ge "$(need_mib F16)" ]; then echo F16
    elif [ "$1" -ge "$(need_mib Q8_0)" ]; then echo Q8_0
    else echo ""
    fi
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

g=$(gpu) || die "no NVIDIA GPU answers — $g. Start with --gpus / the nvidia runtime." 69
pick "${g%% *}" > /dev/null   # a wrong CHANDRA_QUANT stops here
case "${1:-}" in
    which|fetch)
        free=${g%% *}; q=$(pick "$free")
        [ -n "$q" ] || die "GPU 0 has $free MiB free; Q8_0 needs $(need_mib Q8_0) MiB. Set CHANDRA_QUANT=Q6_K to try a smaller one (untested)." 69
        say "GPU 0: $(echo "$g" | cut -d' ' -f4-), $free MiB free → $q"
        [ "$1" = which ] && { echo "$q"; exit 0; }
        fetch "$q"; exit 0 ;;
esac

if [ -f /run/secrets/api_key ]; then key=/run/secrets/api_key
elif [ -n "${API_KEY_FILE:-}" ]; then key=$API_KEY_FILE
elif [ -n "${LLAMA_API_KEY:-}" ]; then key=
else die "no API key: mount one at /run/secrets/api_key (or set API_KEY_FILE / LLAMA_API_KEY)" 64
fi

pid=""        # the model server, while it runs
base=""       # used MiB with our model loaded (the lowest seen while it runs)
q=""          # the model, once picked
free_since="" # since when the GPU has been free for us
stopped=0     # we have stopped, or could not start, at least once: wait UP_AFTER_S before starting
              # (a GPU that just became free may be between two jobs of another program)
why=""        # why we are not serving (logged when it changes)
fail_since="" # since when nvidia-smi has been failing

running() {
    [ -n "$pid" ] || return 1
    st=$(awk '{ print $3 }' "/proc/$pid/stat" 2>/dev/null || echo X)
    [ "$st" != Z ] && [ "$st" != X ]
}

stop() {   # $1: why
    say "stopping the model: $1"
    kill -TERM "$pid" 2>/dev/null || true
    i=0
    while running && [ $i -lt 20 ]; do sleep 0.5; i=$((i + 1)); done
    running && kill -KILL "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    pid=""; base=""; free_since=""; stopped=1
}

trap 'if [ -n "$pid" ]; then kill -TERM "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; fi; exit 0' TERM INT

blocked() {   # $1 free MiB, $2 power W; prints why we may not start, or nothing
    [ -e "$YIELD_FILE" ] && { echo "$YIELD_FILE exists"; return; }
    if [ -n "$POWER_MAX_W" ] && [ "$2" -gt "$POWER_MAX_W" ]; then
        echo "GPU power limit ${2} W is above POWER_MAX_W=${POWER_MAX_W} W (set it on the host: nvidia-smi -pl)"; return
    fi
    qq=${q:-$(pick "$1")}
    [ -n "$qq" ] || { echo "GPU 0 has $1 MiB free; Q8_0 needs $(need_mib Q8_0) (another program is using it?)"; return; }
    [ "$1" -ge "$(need_mib "$qq")" ] || echo "GPU 0 has $1 MiB free; $qq needs $(need_mib "$qq")"
    return 0
}

while :; do
    if ! g=$(gpu); then
        now=$(date +%s)
        [ "$g" = "$why" ] || say "$g"
        why=$g
        [ -n "$fail_since" ] || fail_since=$now
        [ -n "$pid" ] && stop "$g"
        if [ "$NVSMI_FAIL_EXIT_S" -gt 0 ] && [ $((now - fail_since)) -ge "$NVSMI_FAIL_EXIT_S" ]; then
            die "nvidia-smi has failed for $((now - fail_since)) s: exiting so that the restart policy starts a fresh container (it gets its GPU devices again)" 70
        fi
        sleep "$CHECK_S"; continue
    fi
    if [ -n "$fail_since" ]; then
        say "nvidia-smi answers again after $(( $(date +%s) - fail_since )) s"
        fail_since=""; why=""
    fi
    free=$(echo "$g" | cut -d' ' -f1); used=$(echo "$g" | cut -d' ' -f2)
    power=$(echo "$g" | cut -d' ' -f3); name=$(echo "$g" | cut -d' ' -f4-)

    if [ -n "$pid" ]; then
        if ! running; then
            wait "$pid" 2>/dev/null && rc=0 || rc=$?
            say "the model server ended by itself (exit $rc)"
            pid=""; base=""; free_since=""; stopped=1
        elif [ -e "$YIELD_FILE" ]; then
            stop "$YIELD_FILE exists"
        elif [ -n "$POWER_MAX_W" ] && [ "$power" -gt "$POWER_MAX_W" ]; then
            stop "GPU power limit ${power} W is above POWER_MAX_W=${POWER_MAX_W} W"
        elif curl -fs -o /dev/null --max-time 2 http://127.0.0.1:8080/health; then
            if [ -z "$base" ] || [ "$used" -lt "$base" ]; then
                [ -z "$base" ] && say "serving chandra-ocr-2-$q; GPU 0 uses $used MiB with it"
                base=$used
            elif [ $((used - base)) -ge "$OTHERS_MIB" ]; then
                stop "GPU 0 uses $used MiB, $((used - base)) more than with our model alone: another program started"
            fi
        fi
        sleep "$CHECK_S"; continue
    fi

    now=$(date +%s)
    b=$(blocked "$free" "$power")
    if [ -n "$b" ]; then
        [ "$b" = "$why" ] || say "not serving: $b"
        why=$b; free_since=""; stopped=1
        sleep "$CHECK_S"; continue
    fi
    [ -n "$free_since" ] || free_since=$now
    if [ "$stopped" = 1 ] && [ $((now - free_since)) -lt "$UP_AFTER_S" ]; then
        w="waiting until the GPU has been free for ${UP_AFTER_S} s"
        [ "$w" = "$why" ] || say "$w"
        why=$w
        sleep "$CHECK_S"; continue
    fi
    why=""

    if [ -z "$q" ]; then
        q=$(pick "$free")
        say "GPU 0: $name, $free MiB free → $q"
        fetch "$q"
        continue   # the fetch can take minutes: look at the GPU again first
    fi
    say "starting chandra-ocr-2-$q"
    /app/llama-server --model "$MODELS/chandra-ocr-2.$q.gguf" --mmproj "$MODELS/chandra-ocr-2.mmproj-f16.gguf" \
        --alias "chandra-ocr-2-$q" --host 0.0.0.0 --port 8080 \
        --n-gpu-layers 99 --fit off --ctx-size "$((${CTX:-18000} * PARALLEL))" --parallel "$PARALLEL" --cache-ram 0 \
        --reasoning-format none --reasoning-budget 0 \
        --no-webui --no-slots --offline ${key:+--api-key-file "$key"} "$@" &
    pid=$!
    sleep "$CHECK_S"
done
