# Known issues

Found by reading the code (a stability review on 2026-12-26), not yet fixed, and none of them measured in a run. They matter for sessions of several hours.

| Where | What happens | Until it is fixed |
|---|---|---|
| `hmi/factory.py`, under the cockpit | the logs of the factory programs (`log/*.log`, `log/vuc.log`, `car/sf.log`) have no size limit and live in `$XDG_RUNTIME_DIR`, which is memory | restart the factory screens now and then (Reboot NAC empties `log/`), or watch `du -sh $XDG_RUNTIME_DIR/nac-emu-*` |
| `android-auto/bench.py` (`Video`) | when the tap and the wire stop matching ("lost"), `tmp/bench-read-*.bin` and a buffer in memory grow past `BENCH_KEEP_MB` | unplug and plug the phone again |
| `android-auto/bench.py`, `car/virtual-sf.sh` | `tmp/climate/sf.log`, `tmp/climate/climd.log` and `climd.log` of a bench session are not cut by `BENCH_KEEP_MB`; `bench.log` neither | same |
| `cockpit/cirocco.py` | the cluster is drawn again for every CAN frame (about 170 a second with the simulated car), even when nothing it shows has changed | detach and close the cluster if the CPU matters |
| `cockpit/screens.py` (`sweep`) | stopping the factory screens or the bench ends every process whose command line names their run directory: a `tail -f` of yours on one of their logs too | read the logs in the Logs tab, or copy them first |
| `system/virtual-nac.sh`, `android-auto/bench.py` | killed with SIGKILL, they leave qemu (which keeps the run directory locked) or a D-Bus daemon behind | stop them with Ctrl-C or SIGTERM; else `pkill -f` what `ps` shows for the run directory |
| `hmi/src/screend.c` | snapshot requests of the factory programs are never answered and stay allocated until the program ends | none known to be needed |
| `system/gpu.py` (drawing with the graphics card only) | no limit on what waits between the NAC and the graphics server | `NAC_GPU=0` draws in software |
| `cockpit/panels.py` (Coding page) | "Apply and restart" starts the factory screens 1.5 s later even if the window was closed meanwhile; they stop with the cockpit | |
