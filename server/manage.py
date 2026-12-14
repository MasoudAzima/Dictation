"""Admin CLI (run on the server). Examples:
  python manage.py create-key --name his-team --rate 60
  python manage.py list-keys
  python manage.py revoke-key --id 2
  python manage.py usage --days 7
  python manage.py status                # hardware + device preflight (loads no model)
  python manage.py set-device cpu        # validated; restart the service to apply
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from app import config, db, engine as engine_mod, hardware


def _default_env_file():
    return Path(__file__).resolve().parent / ".env"


def _prospective(device):
    return SimpleNamespace(
        DEVICE=device, MODEL_NAME=config.MODEL_NAME, COMPUTE=config.COMPUTE,
        CPU_COMPUTE=config.CPU_COMPUTE, GPU_COMPUTE=config.GPU_COMPUTE,
        CPU_THREADS=config.CPU_THREADS, CPU_WORKERS=config.CPU_WORKERS,
        GPU_DEVICE_INDEX=config.GPU_DEVICE_INDEX)


def _validate(device):
    """Return (resolution_or_None, errors). Explicit GPU must be usable now."""
    device = engine_mod.normalize_device(device)
    errors = []
    model_error = engine_mod.model_path_error(config.MODEL_NAME)
    if model_error:
        errors.append(model_error)
    if device == "cpu":
        cuda_info = {"available": False, "device_count": 0, "compute_types": [],
                     "reason": "not probed (CPU mode)"}
    else:
        cuda_info = hardware.cuda()
    try:
        resolution = engine_mod.resolve_device(
            _prospective(device), cuda_info, hardware.cpu_compute_types(),
            hardware.cpu_threads_default())
    except engine_mod.EngineConfigError as exc:
        return None, errors + [str(exc)]
    return resolution, errors


def _write_device(env_path, device):
    path = Path(env_path)
    lines = []
    if path.exists():
        lines = path.read_text(encoding="utf-8", errors="surrogateescape").splitlines()
    replaced = False
    for i, line in enumerate(lines):
        if line.strip().startswith("WHISPER_DEVICE="):
            lines[i] = f"WHISPER_DEVICE={device}"
            replaced = True
            break
    if not replaced:
        lines.append(f"WHISPER_DEVICE={device}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def cmd_status(args):
    info = engine_mod.FasterWhisperEngine().describe()
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 2 if info["validation_errors"] else 0
    cuda = info.get("cuda") or {}
    host = info.get("hardware") or {}
    print(f"configured_device={info['configured_device']}")
    print(f"intended_device={info.get('intended_device') or '-'}")
    print("active_device=not loaded in this process "
          "(ask the running service: GET /v1/health -> device_active)")
    print(f"compute_type={info.get('compute_type') or '-'}")
    if info.get("reason"):
        print(f"reason={info['reason']}")
    print(f"cuda_available={cuda.get('available')} devices={cuda.get('device_count', 0)} "
          f"compute_types={','.join(cuda.get('compute_types') or []) or '-'}")
    if cuda.get("reason"):
        print(f"cuda_reason={cuda['reason']}")
    print(f"cpu_compute_types={','.join(info.get('cpu_compute_types') or []) or '-'}")
    print(f"model={info.get('model')}")
    if info.get("cpu_threads") is not None:
        print(f"cpu_threads={info['cpu_threads']} cpu_workers={info['cpu_workers']} "
              f"gpu_device_index={info['gpu_index']}")
    cpu = host.get("cpu") or {}
    mem = host.get("memory") or {}
    print(f"cpu={cpu.get('model')} cores={cpu.get('cores')}")
    print(f"memory_mb total={mem.get('total_mb')} available={mem.get('available_mb')}")
    gpus = host.get("gpu")
    if gpus:
        for g in gpus:
            print(f"gpu[{g['index']}]={g['name']} mem={g['memory_used_mb']}/"
                  f"{g['memory_total_mb']}MB util={g['utilization_pct']}%")
    else:
        print("gpu_devices=unavailable (nvidia-smi not usable here)")
    if info["validation_errors"]:
        for err in info["validation_errors"]:
            print(f"ERROR: {err}", file=sys.stderr)
        return 2
    print("validation=ok")
    return 0


def cmd_set_device(args):
    device = engine_mod.normalize_device(args.device)
    _resolution, errors = _validate(device)
    if errors and not args.force:
        for err in errors:
            print(f"refused: {err}", file=sys.stderr)
        return 2
    if errors:
        print("warning: writing invalid device settings (--force)", file=sys.stderr)
    env_path = Path(args.env_file) if args.env_file else _default_env_file()
    _write_device(env_path, device)
    print(f"WHISPER_DEVICE={device} written to {env_path}; "
          "restart the service to apply (running sessions are not interrupted).")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-key"); c.add_argument("--name", required=True); c.add_argument("--rate", type=int)
    sub.add_parser("list-keys")
    r = sub.add_parser("revoke-key"); r.add_argument("--id", type=int, required=True)
    u = sub.add_parser("usage"); u.add_argument("--days", type=int, default=7)
    sub.add_parser("status").add_argument("--json", action="store_true")
    s = sub.add_parser("set-device")
    s.add_argument("device", choices=["cpu", "gpu", "cuda", "auto"])
    s.add_argument("--env-file")
    s.add_argument("--force", action="store_true",
                   help="write even if validation fails (e.g. staging for another host)")
    args = p.parse_args(argv)

    if args.cmd == "create-key":
        kid, key = db.create_key(args.name, args.rate)
        print(f"id={kid}\nAPI key (shown once, store it safely):\n{key}")
    elif args.cmd == "list-keys":
        for k in db.list_keys():
            print(k["id"], k["name"], k["prefix"] + "...", f"rate={k['rate_limit_per_min']}/min",
                  "REVOKED" if k["revoked"] else "active",
                  time.strftime("%Y-%m-%d", time.localtime(k["created_at"])))
    elif args.cmd == "revoke-key":
        print("revoked" if db.revoke_key(args.id) else "not found")
    elif args.cmd == "usage":
        for row in db.usage_summary(args.days):
            print(row)
    elif args.cmd == "status":
        return cmd_status(args)
    elif args.cmd == "set-device":
        return cmd_set_device(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
