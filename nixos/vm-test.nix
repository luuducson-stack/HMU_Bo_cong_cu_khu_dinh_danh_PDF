# Real NixOS check (Task 9b): boots a NixOS VM with one normal user and runs the app from a copy of this repo in that user's home.
# Python, Tesseract, zenity and xdg-utils come from nix/pkgs.nix (the pinned nixpkgs of shell.nix), so the VM needs no network.
# Run: nix build -L --no-link -f nixos/vm-test.nix   (needs KVM; see .github/workflows/nixos.yml)
let
  hmu = import ../nix/pkgs.nix;
  inherit (hmu) pkgs;
  # The repo as /nix/store source, without git data and build leftovers.
  src = builtins.path {
    path = ../.;
    name = "hmu-src";
    filter = path: _type: !(builtins.elem (baseNameOf path) [ ".git" "node_modules" "__pycache__" ]);
  };
in
pkgs.testers.runNixOSTest {
  name = "hmu-nixos";
  # node.pkgs is already `pkgs` here: runNixOSTest takes it from the pkgs it is called on.

  nodes.machine = _: {
    users.users.alice.isNormalUser = true;
    # With docs on, the system path wants the doc output of python, which the binary cache does not have and which fails to build here.
    documentation.enable = false;
    # A desktop NixOS has polkit. Without it logind refuses `systemd-inhibit` to a normal user ("Failed to inhibit: Access denied",
    # seen in an earlier run of this test), and the app then runs the queue without the sleep inhibitor.
    security.polkit.enable = true;
    # alice is logged in on tty1: an active local session, like the desktop user who runs the tool. From a session-less `su`
    # logind answers `systemd-inhibit --what=sleep` with "Access denied ... requires interactive authentication".
    services.getty.autologinUser = "alice";
    # The same programs `nix-shell` puts on PATH: python (with PyMuPDF and pypdf), tesseract (vie, eng), zenity, xdg-user-dir, xdg-open.
    environment.systemPackages = hmu.runtimeInputs ++ [ pkgs.curl ];
    # The queue wants 2 GiB of free disk and 1 GiB of free RAM before it starts a file.
    virtualisation = {
      memorySize = 4096;
      cores = 2;
      diskSize = 6144;
    };
  };

  testScript = ''
    import json
    import shlex
    import time

    PORT = 8765
    URL = "http://127.0.0.1:%d" % PORT


    def alice(command):
        return machine.succeed("su -l alice -c " + shlex.quote(command))


    def api(method, path, body=None, token=""):
        command = "curl -fsS -X %s %s%s" % (method, URL, path)
        if method == "POST":
            command += " -H 'Content-Type: application/json' -H %s -d %s" % (
                shlex.quote("X-HMU-Token: " + token),
                shlex.quote(json.dumps(body or {})),
            )
        return json.loads(machine.succeed(command))


    def start_server():
        # The app is started from alice's tty1 session (a script typed at the prompt), so it runs inside that session.
        # cd and the background command are separate, so $! is the python process itself.
        machine.succeed(
            "printf '%s\\n' 'cd /home/alice/hmu' "
            "'HMU_NIX=1 PYTHONIOENCODING=utf-8 setsid python -X utf8 app.py --no-browser --port " + str(PORT) + " --root /home/alice/HMU_JOBS"
            " >> /home/alice/server.log 2>&1 < /dev/null &' 'echo $! > /home/alice/server.pid' > /home/alice/start.sh"
        )
        machine.succeed("chown alice:users /home/alice/start.sh")
        machine.send_chars("sh /home/alice/start.sh\n")
        machine.wait_until_succeeds("curl -fsS -o /dev/null " + URL + "/", timeout=120)


    def wait_for(description, condition, seconds, interval=1):
        deadline = time.time() + seconds
        while time.time() < deadline:
            value = condition()
            if value:
                return value
            time.sleep(interval)
        raise Exception("timed out: " + description)


    failures = []


    def check(description, ok):
        print(("PASS: " if ok else "FAIL: ") + description)
        if not ok:
            failures.append(description)


    def diagnose():
        for command in [
            "tail -n 40 /home/alice/server.log",
            "find /home/alice/HMU_JOBS -name '*.log' -print -exec tail -n 40 {} +",
            "systemd-inhibit --list --no-pager",
            "ps -eo pid,user,args | grep -E 'python|sleep|inhibit' | grep -v grep",
            "curl -s " + URL + "/batch/status",
            "free -m; df -h /home/alice",
        ]:
            print("$ " + command)
            print(machine.execute(command)[1])


    start_all()
    machine.wait_for_unit("multi-user.target")
    machine.wait_for_unit("systemd-logind.service")

    try:
        with subtest("alice is logged in on tty1 (an active local session)"):
            machine.wait_until_tty_matches("1", "alice@")
            print(machine.succeed("loginctl list-sessions --no-pager"))
            session = machine.succeed("loginctl list-sessions --no-legend | awk '/alice/ {print $1; exit}'").strip()
            print(machine.succeed("loginctl show-session " + session + " -p Type -p Class -p Seat -p Active -p State"))

        with subtest("the repo is copied into alice's home"):
            machine.succeed("cp -r --no-preserve=mode,ownership ${src} /home/alice/hmu")
            machine.succeed("chown -R alice:users /home/alice/hmu")

        with subtest("alice has a Desktop folder with a Vietnamese name, set through xdg-user-dirs"):
            desktop_name = "Màn hình nền"
            alice('mkdir -p ~/.config "$HOME/%s"' % desktop_name)
            alice("printf 'XDG_DESKTOP_DIR=\"$HOME/%s\"\\n' > ~/.config/user-dirs.dirs" % desktop_name)
            desktop = alice("xdg-user-dir DESKTOP").strip()
            assert desktop == "/home/alice/" + desktop_name, desktop

        with subtest("the app starts as alice and answers HTTP 200"):
            start_server()
            token = api("GET", "/state")["token"]

        with subtest("the workspace is created where xdg-user-dir says the Desktop is"):
            workspace = api("POST", "/workspace/init", {"workspace_name": "ws_vm"}, token)
            print(workspace)
            assert workspace["workspace_dir"].startswith(desktop + "/"), (workspace["workspace_dir"], desktop)
            assert api("GET", "/workspace/state")["data_root"] == workspace["data_root"]

        with subtest("two synthetic PDFs go through the queue to NEEDS_REVIEW"):
            data_root = workspace["data_root"]
            make = (
                "from pathlib import Path; from benchmarks.benchmark_workflow import build_pdf; "
                "r = Path(%r); (r / 'BN_A').mkdir(); (r / 'BN_B').mkdir(); "
                "build_pdf(r / 'BN_A' / 'phieu_scan.pdf', 8, 'scan'); build_pdf(r / 'BN_B' / 'ho_so.pdf', 6, 'native')"
                % data_root
            )
            alice("cd ~/hmu; python -X utf8 -c " + shlex.quote(make))
            files = [data_root + "/BN_A/phieu_scan.pdf", data_root + "/BN_B/ho_so.pdf"]
            queued = api("POST", "/batch/enqueue", {"paths": files}, token)
            assert len(queued["ids"]) == 2, queued
            api("POST", "/batch/resume", {}, token)

            running = ("PREPARING", "EXPORTING", "VERIFYING")
            status = wait_for(
                "the coordinator has a pid and a file is running",
                lambda: (
                    lambda s: s
                    if s["coordinator"].get("pid") and any(job["state"] in running for job in s["jobs"])
                    else None
                )(
                    api("GET", "/batch/status")
                ),
                60,
                0.2,
            )
            coordinator = status["coordinator"]["pid"]
            # systemd-inhibit shows HMU while the queue runs (the coordinator holds it for as long as a file is active)
            inhibited = machine.execute(
                "for i in $(seq 1 25); do systemd-inhibit --list --no-pager | grep -q HMU && exit 0; sleep 0.2; done; exit 1"
            )[0]
            print(machine.succeed("systemd-inhibit --list --no-pager"))
            check("systemd-inhibit --list shows the HMU inhibitor while the queue runs", inhibited == 0)

        with subtest("killing the server does not stop the queue coordinator"):
            alice("kill -9 $(cat ~/server.pid)")
            machine.wait_until_fails("curl -fsS -o /dev/null " + URL + "/", timeout=60)
            alive = machine.execute("grep -qE '^State:[[:space:]]+[RSDT]' /proc/%d/status" % coordinator)[0] == 0
            check("the coordinator is still running after the server was killed", alive)
            # it finishes both files by itself and exits
            machine.wait_until_fails("test -d /proc/%d" % coordinator, timeout=600)

        with subtest("after a new server start both files wait for review"):
            start_server()
            final = api("GET", "/batch/status")
            print([(job["source_name"], job["state"], job["qc_status"]) for job in final["jobs"]])
            check(
                "both files are NEEDS_REVIEW",
                sorted(job["state"] for job in final["jobs"]) == ["NEEDS_REVIEW", "NEEDS_REVIEW"],
            )

        diagnose()
        assert not failures, failures
    except Exception:
        diagnose()
        raise
  '';
}
